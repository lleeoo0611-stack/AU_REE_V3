"""Compare hash-pinned Tesseract models on the same offline source-visible lines."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from gzip import decompress
from hashlib import sha256
import json
from math import ceil, floor
from os import environ
from pathlib import Path
from random import Random
import re
from shutil import which
from subprocess import run
from tarfile import open as open_tar
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .documents import OCRConfig, run_tesseract
from .ocr_benchmark import character_comparison, count_displaced_tokens, literal_text, visible_lines
from .region_ocr import OCRImage, words_from_tesseract_tsv
from .sources import ContentStore

DEFAULT_PROFILE = Path("config/research_profiles/ocr_extraction_experiment_v1.json")
MODEL_ROLES = ("stock_fast", "stock_best", "tuned")
HOLDOUTS = ("fixed_holdout", "holdout")
HASH = re.compile(r"[a-f0-9]{64}")
NUMERIC = re.compile(r"(?<!\w)[−+\-]?(?:\d+(?:[.,]\d+)*|\.\d+)\s*%?")
EDIT_KINDS = ("deletion", "insertion", "substitution")
ERROR_KINDS = ("chemical_formula", "percent_or_ppm", "decimal_or_thousands_separator",
               "table_line_like_glyph", "other_character")


def sha_file(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def tool_fingerprint(name):
    """Fingerprint executable and resolved shared libraries without runtime addresses."""
    selected = which(name)
    if selected is None:
        raise FileNotFoundError(f"{name} is missing")
    path = Path(selected).resolve()
    version = run([path, "--version"], capture_output=True, check=True, timeout=10)
    dependencies = run(["ldd", path], capture_output=True, check=True, text=True, timeout=10)
    if "not found" in dependencies.stdout:
        raise ValueError(f"{name} has unresolved shared libraries")
    libraries = sorted(set(re.findall(r"(?:=>\s+|^\s*)(/[^\s]+)", dependencies.stdout, re.M)))
    return {"binary_sha256": sha_file(path), "version": (version.stdout + version.stderr).decode().strip(),
            "libraries": {Path(item).name: sha_file(item) for item in libraries}}


def load_profile(path):
    raw = Path(path).read_bytes()
    profile = json.loads(raw)
    if profile.get("schema") != "ocr-extraction-experiment-v1" or set(profile["models"]) != set(MODEL_ROLES):
        raise ValueError("Unsupported OCR experiment profile")
    hashes = [entry["sha256"] for entry in profile["models"].values() if entry["sha256"] is not None]
    if len(set(hashes)) != len(hashes) or not all(HASH.fullmatch(digest) for digest in hashes):
        raise ValueError("OCR model roles must have distinct, valid SHA-256 digests")
    return profile, sha256(raw).hexdigest()


def validate_partitions(pairs):
    """Disallow leakage by exact original, issuer, family, or identical image."""
    claimed = {}
    for pair in pairs:
        partition = pair["partition"]
        if partition not in {"train", *HOLDOUTS}:
            raise ValueError(f"Unsupported OCR pair partition: {partition}")
        identifiers = {
            "source": [pair["source_sha256"]], "image": [pair["image_sha256"]],
            "family": [pair["component_sha256"], *pair.get("family_ids", ())],
            "issuer": pair.get("issuer_ids", ()),
        }
        if partition != "fixed_holdout" and (not identifiers["issuer"] or not pair.get("family_ids")):
            raise ValueError("Expanded OCR pair lacks an issuer or source family")
        for kind, values in identifiers.items():
            for value in values:
                if claimed.setdefault((kind, value), partition) != partition:
                    raise ValueError(f"OCR holdout leakage by {kind}: {value}")


def load_corpora(paths):
    pairs = []
    inputs = {}
    for path in paths:
        payload = Path(path).read_bytes()
        manifest = json.loads(payload)
        if manifest.get("schema") != "source-visible-ocr-corpus-v1":
            raise ValueError("Unsupported OCR line manifest")
        inputs[Path(path).name] = sha256(payload).hexdigest()
        if "fixed_holdout" in manifest["counts"] and manifest["counts"]["fixed_holdout"] == len(manifest["pairs"]):
            if not all(p["partition"] == "fixed_holdout" for p in manifest["pairs"]):
                raise ValueError("Wrong OCR fixed holdout label")
        pairs.extend(manifest["pairs"])
    if len(inputs) != len(paths):
        raise ValueError("Use distinct OCR manifest names")
    validate_partitions(pairs)
    locations = {(p["source_sha256"], p["physical_page"], tuple(p["bbox"])) for p in pairs}
    if len(locations) != len(pairs):
        raise ValueError("Duplicate source-visible OCR line")
    return pairs, inputs


class LineAssets:
    """Resolve verified OCR pair artifacts from directory or compressed CAS."""

    def __init__(self, stack, roots):
        self.stores = []
        self.archives = []
        for path in roots:
            path = Path(path)
            if path.is_dir():
                self.stores.append(ContentStore(path))
            else:
                self.archives.append(stack.enter_context(ZipFile(path)))

    def read(self, digest):
        if not HASH.fullmatch(digest):
            raise ValueError("Invalid OCR artifact SHA-256")
        for store in self.stores:
            if store.path(digest).is_file():
                return store.read(digest)
        for archive in self.archives:
            member = f"objects/{digest}"
            if member not in archive.NameToInfo:
                continue
            payload = archive.read(member)
            if sha256(payload).hexdigest() != digest:
                raise ValueError(f"OCR artifact SHA-256 mismatch: {digest}")
            return payload
        raise FileNotFoundError(f"The OCR corpus CAS has no object {digest}")


def model_path(profile, role, path):
    expected = profile["models"][role]["sha256"]
    if expected is None or not path:
        return None
    path = Path(path)
    if sha_file(path) != expected:
        raise ValueError(f"Tesseract {role} model SHA-256 differs from the experiment profile")
    return path


def _numeric(text):
    return " ".join("".join(match.group().split()) for match in NUMERIC.finditer(text))


def score_text(expected, observed):
    text = character_comparison(literal_text(expected), literal_text(observed))
    numeric = character_comparison(_numeric(expected), _numeric(observed))
    return {"text": text, "numeric": numeric}


def _aggregate(comparisons):
    counts = {field: sum(row[field] for row in comparisons)
              for field in ("expected_chars", "observed_chars", "edit_distance", "exact_line")}
    denominator = counts["expected_chars"]
    counts["cer"] = counts["edit_distance"] / denominator if denominator else None
    for field, categories in (("edit_operations", EDIT_KINDS), ("character_error_classes", ERROR_KINDS)):
        nested = Counter()
        for row in comparisons:
            nested.update(row[field])
        counts[field] = {category: nested[category] for category in categories}
    return counts


def aggregate_scores(rows):
    return {partition: {
        name: {"lines": len(subset), **{field: _aggregate([r[field] for r in subset])
                                      for field in ("text", "numeric")}}
        for name, subset in (("all", group), ("resource_table", [r for r in group if r["resource_table"]]))
    } for partition in HOLDOUTS if (group := [r for r in rows if r["partition"] == partition])}


def _score_line(pair, assets, config, results, native_positions):
    image = assets.read(pair["image_sha256"])
    expected = assets.read(pair["text_sha256"]).decode("utf-8")
    prediction = run_tesseract(image, config)
    prediction_sha = results.put(prediction.encode())
    row = {key: pair[key] for key in ("partition", "component_sha256", "source_sha256", "physical_page",
                                     "image_sha256", "text_sha256", "resource_table")}
    row.update(prediction_sha256=prediction_sha, **score_text(expected, prediction))
    if native_positions is not None:
        row["column_displacement"] = _displacement(native_positions.get(_position_key(pair)), image, config)
    return row


def evaluate(profile, pairs, assets, local_models, results, workers, *, native_positions=None):
    """Produce measured rows for available models and explicit missing comparisons."""
    holdout = [pair for pair in pairs if pair["partition"] in HOLDOUTS]
    environ["OMP_THREAD_LIMIT"] = "1"
    models = {}
    for role in MODEL_ROLES:
        path = model_path(profile, role, local_models.get(role))
        if path is None:
            models[role] = {"status": "BLOCKED", "detail": "Exact offline model bytes or SHA pin unavailable"}
            continue
        model = path.read_bytes()
        if results.put(model) != profile["models"][role]["sha256"]:
            raise ValueError("OCR model changed while staging")
        with TemporaryDirectory(dir=results.root) as stage, ThreadPoolExecutor(workers) as pool:
            staged = Path(stage) / "eng.traineddata"
            staged.write_bytes(model)
            if native_positions is not None:
                # An isolated tessdata directory does not inherit the system TSV preset.
                tsv = staged.parent / "configs" / "tsv"
                tsv.parent.mkdir()
                tsv.write_text("tessedit_create_tsv 1\n", encoding="ascii")
            config = OCRConfig(staged, profile["dpi"], profile["page_segmentation_mode"])
            rows = list(pool.map(lambda p: _score_line(p, assets, config, results, native_positions), holdout))
        models[role] = {"status": "PASS", "model_sha256": profile["models"][role]["sha256"],
                        "rows_sha256": results.put(json_bytes(rows)), "scores": aggregate_scores(rows)}
    return models



def _original_position(page, pair, lines, dpi):
    import pymupdf

    # R85 fingerprints the newline-terminated ground-truth file verbatim.
    suffix = "\n" if pair["partition"] == "fixed_holdout" else ""
    confirmed = [line for line in lines if line.bbox == tuple(pair["text_bbox"])
                 and sha256((line.text + suffix).encode()).hexdigest() == pair["text_sha256"]]
    if len(confirmed) != 1:
        return None
    zoom = dpi / 72
    image = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=pymupdf.Rect(pair["bbox"]),
                            colorspace=pymupdf.csGRAY, alpha=False)
    if sha256(image.tobytes("png")).hexdigest() != pair["image_sha256"]:
        return None
    return confirmed[0], (image.x, image.y), (image.width, image.height), pair["bbox"]


def _position_key(pair):
    return pair["source_sha256"], pair["physical_page"], tuple(pair["bbox"]), pair["image_sha256"]


def _native_holdout_positions(pairs, originals, dpi):
    """Require the same original token boxes, text and raster before scoring column location."""
    import pymupdf

    plans = defaultdict(lambda: defaultdict(list))
    for pair in pairs:
        if pair["partition"] in HOLDOUTS:
            plans[pair["source_sha256"]][pair["physical_page"]].append(pair)
    positions = {}
    for digest, pages in plans.items():
        with pymupdf.open(stream=originals.read(digest), filetype="pdf") as pdf:
            for number, lines in pages.items():
                page = pdf[number - 1]
                native = visible_lines(page, tuple(page.rect))
                for pair in lines:
                    position = _original_position(page, pair, native, dpi)
                    if position is None and pair["partition"] == "fixed_holdout":
                        # R85 also recorded lines restricted to the reported crop.
                        cropped = visible_lines(page, tuple(pair["bbox"]))
                        position = _original_position(page, pair, cropped, dpi)
                    positions[_position_key(pair)] = position
    return positions


def _displacement(position, png, config):
    if position is None:
        return None
    native, origin, size, clip = position
    image = OCRImage(png, tuple(clip), config.dpi, origin, size)
    observed = words_from_tesseract_tsv(run_tesseract(png, config, tsv=True), image, 0)
    return count_displaced_tokens(native, observed)


def _cer_intervals(rows, evaluation):
    """Percentile 95% CER intervals, resampling entire issuer-family components."""
    groups = defaultdict(lambda: [0, 0, 0, 0])
    for row in rows:
        totals = groups[row["component_sha256"]]
        for index, field in enumerate(("text", "numeric")):
            totals[2 * index] += row[field]["edit_distance"]
            totals[2 * index + 1] += row[field]["expected_chars"]
    return _cluster_intervals(groups, evaluation)


def _cluster_intervals(groups, evaluation):
    random = Random(evaluation["resampling_seed"])
    clusters = [groups[key] for key in sorted(groups)]
    rates = {"text": [], "numeric": []}
    for _ in range(evaluation["resamples"]):
        if not clusters:
            break
        totals = tuple(map(sum, zip(*random.choices(clusters, k=len(clusters)), strict=True)))
        for index, field in enumerate(rates):
            edits, characters = totals[2 * index:2 * index + 2]
            if characters:
                rates[field].append(edits / characters)
    return {"issuer_family_clusters": len(clusters), **{field: _percentile_bounds(values)
                                                          for field, values in rates.items()}}


def _percentile_bounds(values):
    rates = sorted(values)
    if not rates:
        return None
    last = len(rates) - 1
    return [rates[floor(last * .025)], rates[ceil(last * .975)]]


def _frozen_scores(archive, benchmark):
    rows = {}
    for role in MODEL_ROLES:
        payload = decompress(archive.extractfile(f"line-scores-{role}.json.gz").read())
        saved = benchmark["models"][role]
        scores = json.loads(payload)
        if sha256(payload).hexdigest() != saved["rows_sha256"] or aggregate_scores(scores) != saved["scores"]:
            raise ValueError(f"Frozen OCR rows or point estimates differ for {role}")
        rows[role] = [row for row in scores if row["partition"] == "holdout"]
    return rows


def _paired_intervals(candidate, baseline, evaluation):
    identity = ("component_sha256", "source_sha256", "physical_page", "image_sha256",
                "text_sha256", "resource_table")
    groups = defaultdict(lambda: [0, 0, 0, 0])
    for left, right in zip(candidate, baseline, strict=True):
        if any(left[key] != right[key] for key in identity):
            raise ValueError("Frozen OCR comparison does not have matching lines")
        totals = groups[left["component_sha256"]]
        for index, field in enumerate(("text", "numeric")):
            if left[field]["expected_chars"] != right[field]["expected_chars"]:
                raise ValueError("Paired OCR denominators differ")
            totals[2 * index] += left[field]["edit_distance"] - right[field]["edit_distance"]
            totals[2 * index + 1] += left[field]["expected_chars"]
    return _cluster_intervals(groups, evaluation)


def paired_ocr_adoption(archive_path, profile):
    """Reassess R87 without changing historical scores or running inference."""
    evaluation = profile["evaluation"]
    policy = evaluation["paired_difference_gate"]
    with open_tar(archive_path) as archive:
        benchmark = json.load(archive.extractfile("benchmark.json"))
        frozen_profile = archive.extractfile("assessment-profile.json").read()
        frozen_evaluation = json.loads(frozen_profile)["evaluation"]
        if (sha256(frozen_profile).hexdigest() != benchmark["profile_sha256"]
                or any(evaluation[key] != frozen_evaluation[key] for key in ("resampling_seed", "resamples"))):
            raise ValueError("Paired OCR bootstrap must use the frozen R87 resampling settings")
        rows = _frozen_scores(archive, benchmark)
    if any(len(group) != policy["grouped_holdout_lines"] for group in rows.values()):
        raise ValueError("Unexpected R87 grouped holdout size")
    points = {role: {field: model["scores"]["holdout"]["all"][field]["cer"]
                     for field in ("text", "numeric")} for role, model in benchmark["models"].items()}
    comparisons = []
    for candidate, baseline, adoption in (
        ("tuned", "stock_best", True), ("stock_best", "stock_fast", True), ("tuned", "stock_fast", False)
    ):
        intervals = _paired_intervals(rows[candidate], rows[baseline], evaluation)
        numeric = intervals["numeric"]
        comparisons.append({"candidate": candidate, "baseline": baseline, "adoption_test": adoption,
                            "status": ("PASS" if numeric and numeric[1] < policy["strict_upper_bound"]
                                       else "FAIL") if adoption else "REFERENCE_ONLY",
                            "point_difference": {field: points[candidate][field] - points[baseline][field]
                                                 for field in ("text", "numeric")},
                            "intervals": intervals})
    return {"schema": "ocr-paired-adoption-v1", "archive_sha256": sha_file(archive_path),
            "policy": policy, "resampling_seed": evaluation["resampling_seed"],
            "resamples": evaluation["resamples"], "frozen_points": points, "historical_gate": benchmark["adoption"],
            "row_sha256": {role: benchmark["models"][role]["rows_sha256"] for role in MODEL_ROLES},
            "comparisons": comparisons}


def _interval_groups(rows, evaluation):
    groups = {"grouped_all": [row for row in rows if row["partition"] == "holdout"],
              "grouped_resource": [row for row in rows if row["partition"] == "holdout" and row["resource_table"]],
              "fixed_all": [row for row in rows if row["partition"] == "fixed_holdout"]}
    return {key: {"confidence_interval": _cer_intervals(group, evaluation),
                  "position_scored_lines": sum(row.get("column_displacement") is not None for row in group),
                  "column_displacement_count": sum(row.get("column_displacement") or 0 for row in group)}
            for key, group in groups.items()}


def _interval_gate(models, groups, baseline, candidate):
    if baseline not in groups or candidate not in groups:
        return {"status": "BLOCKED"}
    baseline_ci, candidate_ci = [groups[role]["grouped_all"]["confidence_interval"]["numeric"]
                                 for role in (baseline, candidate)]
    baseline_cer, candidate_cer = [models[role]["scores"]["holdout"]["all"]["numeric"]["cer"]
                                   for role in (baseline, candidate)]
    if None in (baseline_ci, candidate_ci, baseline_cer, candidate_cer):
        return {"status": "BLOCKED"}
    passed = candidate_cer < baseline_cer and candidate_ci[1] < baseline_ci[0]
    deletion_difference = (models[candidate]["scores"]["holdout"]["all"]["text"]["edit_operations"]["deletion"]
                           - models[baseline]["scores"]["holdout"]["all"]["text"]["edit_operations"]["deletion"])
    return {"status": "PASS" if passed else "FAIL", "baseline": baseline, "candidate": candidate,
            "baseline_numeric_cer": baseline_cer, "candidate_numeric_cer": candidate_cer,
            "baseline_numeric_ci": baseline_ci, "candidate_numeric_ci": candidate_ci,
            "grouped_text_deletion_difference": deletion_difference}


def assess_interval_comparisons(models, results, evaluation):
    """Compare R87 candidates independently under the grouped 95% interval rule."""
    groups = {role: _interval_groups(json.loads(results.read(model["rows_sha256"])), evaluation)
              for role, model in models.items() if model["status"] == "PASS"}
    return {"resamples": evaluation["resamples"], "seed": evaluation["resampling_seed"],
            "confidence_level": .95, "resampling_unit": "issuer-family component",
            "groups": groups, "tuned_vs_stock_best": _interval_gate(models, groups, "stock_best", "tuned"),
            "stock_best_vs_stock_fast": _interval_gate(models, groups, "stock_fast", "stock_best")}

def _error_regressions(best, tuned, seed, runs, alpha):
    """One-sided issuer-family cluster bootstrap with a corrected family-wise rate."""
    comparisons = tuple(zip(best, tuned, strict=True))
    grouped = {}
    for baseline, trial in comparisons:
        group = grouped.setdefault(baseline["component_sha256"], Counter())
        for category in ERROR_KINDS:
            group[category] += (trial["text"]["character_error_classes"].get(category, 0)
                                - baseline["text"]["character_error_classes"].get(category, 0))
    flags = {}
    for category in ERROR_KINDS:
        changes = [counts[category] for counts in grouped.values()]
        if sum(changes) <= 0:
            continue
        random = Random(seed)
        tail = sum(sum(random.choices(changes, k=len(changes))) <= 0 for _ in range(runs))
        probability = (1 + tail) / (1 + runs)
        flags[category] = {"additional_errors": sum(changes), "p": probability,
                           "significant": probability <= alpha}
    return flags


def assess_model_adoption(models, results, evaluation):
    """Assess the experimental model gate without publishing any OCR evidence."""
    if any(models[role]["status"] != "PASS" for role in MODEL_ROLES):
        return {"status": "BLOCKED", "detail": "Same-holdout model comparison cannot be completed"}
    best = models["stock_best"]["scores"]
    tuned = models["tuned"]["scores"]
    if any(set(models[role]["scores"]) != set(HOLDOUTS) for role in MODEL_ROLES):
        return {"status": "BLOCKED", "detail": "Both issuer-family and fixed holdouts are required"}
    measures = {partition: {kind: (best[partition][kind]["numeric"]["cer"], tuned[partition][kind]["numeric"]["cer"])
                            for kind in ("all", "resource_table")}
                for partition in HOLDOUTS}
    if any(None in values for kinds in measures.values() for values in kinds.values()):
        return {"status": "BLOCKED", "detail": "A holdout subset has no numeric characters"}
    best_rows, tuned_rows = (json.loads(results.read(models[role]["rows_sha256"]))
                             for role in ("stock_best", "tuned"))
    alpha = evaluation["error_class_family_alpha"] / (2 * len(HOLDOUTS) * len(ERROR_KINDS))
    risks = _holdout_regressions(best_rows, tuned_rows, evaluation, alpha)
    improvement = all(candidate < baseline for baseline, candidate in measures["holdout"].values())
    deteriorated = any(outcome["significant"] for categories in risks.values() for outcome in categories.values())
    return {"status": "PASS" if improvement and not deteriorated else "FAIL",
            "numeric_pair_order": ["stock_best", "tuned"], "numeric_cer": measures,
            "error_regressions": risks, "per_test_alpha": alpha,
            "detail": "Experimental comparison only; existing deterministic admission still applies"}


def _holdout_regressions(best, tuned, evaluation, alpha):
    risks = {}
    for partition in HOLDOUTS:
        for subset in ("all", "resource_table"):
            test = lambda row: row["partition"] == partition and (subset == "all" or row["resource_table"])
            risks[f"{partition}/{subset}"] = _error_regressions(
                list(filter(test, best)), list(filter(test, tuned)), evaluation["resampling_seed"],
                evaluation["resamples"], alpha)
    return risks


def _arguments():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    cli.add_argument("--corpus", type=Path, action="append", required=True)
    cli.add_argument("--input-cas", type=Path, action="append", required=True)
    cli.add_argument("--output-cas", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--workers", type=int, default=1)
    cli.add_argument("--interval-comparison", action="store_true")
    cli.add_argument("--original-cas", type=Path, help="Verify token geometry from the frozen original PDFs")
    cli.add_argument("--expected-sha256", help="Verify the exact replayed benchmark receipt")
    for role in MODEL_ROLES:
        cli.add_argument("--" + role.replace("_", "-"), type=Path)
    return cli.parse_args()


def main():
    args = _arguments()
    profile, profile_sha = load_profile(args.profile)
    pairs, inputs = load_corpora(args.corpus)
    models = {role: getattr(args, role) for role in MODEL_ROLES}
    results = ContentStore(args.output_cas)
    results.put(args.profile.read_bytes())
    for manifest in args.corpus:
        results.put(manifest.read_bytes())
    positions = (_native_holdout_positions(pairs, ContentStore(args.original_cas), profile["dpi"])
                 if args.original_cas else None)
    with ExitStack() as stack:
        assets = LineAssets(stack, args.input_cas)
        scores = evaluate(profile, pairs, assets, models, results, args.workers, native_positions=positions)
    receipt = {"schema": "ocr-model-holdout-benchmark-v1", "profile_sha256": profile_sha, "corpora": inputs,
               "tool": tool_fingerprint("tesseract"), "evaluator_sha256": results.put(Path(__file__).read_bytes()),
               "normalization": "R85 literal Unicode and ordered signed numeric tokens",
               "model_comparison_level": "line raster; numeric token order, without inferred cell positions",
               "models": scores, "adoption": assess_model_adoption(scores, results, profile["evaluation"])}
    if args.interval_comparison:
        receipt["interval_comparison"] = assess_interval_comparisons(scores, results, profile["evaluation"])
    payload = json_bytes(receipt)
    digest = results.put(payload)
    if args.expected_sha256 and args.expected_sha256 != digest:
        raise SystemExit(f"OCR benchmark expected {args.expected_sha256}, observed {digest}")
    args.out.write_bytes(payload)
    print(digest)


if __name__ == "__main__":
    main()
