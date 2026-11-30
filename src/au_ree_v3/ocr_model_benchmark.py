"""Compare hash-pinned Tesseract models on the same offline source-visible lines."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import json
from os import environ
from pathlib import Path
from random import Random
import re
from shutil import which
from subprocess import run
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .documents import OCRConfig, run_tesseract
from .ocr_benchmark import character_comparison, literal_text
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


def _score_line(pair, assets, config, results):
    image = assets.read(pair["image_sha256"])
    expected = assets.read(pair["text_sha256"]).decode("utf-8")
    prediction = run_tesseract(image, config)
    prediction_sha = results.put(prediction.encode())
    return {key: pair[key] for key in ("partition", "component_sha256", "source_sha256", "physical_page",
                                      "image_sha256", "text_sha256", "resource_table")} | {
        "prediction_sha256": prediction_sha, **score_text(expected, prediction)
    }


def evaluate(profile, pairs, assets, local_models, results, workers):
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
            config = OCRConfig(staged, profile["dpi"], profile["page_segmentation_mode"])
            rows = list(pool.map(lambda p: _score_line(p, assets, config, results), holdout))
        models[role] = {"status": "PASS", "model_sha256": profile["models"][role]["sha256"],
                        "rows_sha256": results.put(json_bytes(rows)), "scores": aggregate_scores(rows)}
    return models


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
    with ExitStack() as stack:
        assets = LineAssets(stack, args.input_cas)
        scores = evaluate(profile, pairs, assets, models, results, args.workers)
    receipt = {"schema": "ocr-model-holdout-benchmark-v1", "profile_sha256": profile_sha, "corpora": inputs,
               "tool": tool_fingerprint("tesseract"), "evaluator_sha256": results.put(Path(__file__).read_bytes()),
               "normalization": "R85 literal Unicode and ordered signed numeric tokens",
               "model_comparison_level": "line raster; numeric token order, without inferred cell positions",
               "models": scores, "adoption": assess_model_adoption(scores, results, profile["evaluation"])}
    payload = json_bytes(receipt)
    digest = results.put(payload)
    if args.expected_sha256 and args.expected_sha256 != digest:
        raise SystemExit(f"OCR benchmark expected {args.expected_sha256}, observed {digest}")
    args.out.write_bytes(payload)
    print(digest)


if __name__ == "__main__":
    main()
