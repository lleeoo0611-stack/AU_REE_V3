"""Rebuild auditable extraction-only table role classifiers and held-out receipts."""

from collections import Counter
import gzip
from hashlib import sha256
from importlib.metadata import version
import json
from math import exp, fsum, isfinite
from pathlib import Path
import re
from resource import RUSAGE_SELF, getrusage
from time import perf_counter
from unicodedata import normalize

from .contracts import canonical_json
from .normalization import KNOWN_OXIDE_SPECIES
from .sources import ContentStore

FEATURE_VERSION = "original-table-role-features-v1"
MODEL_VERSION = "table-role-logistic-regression-v1"
SEED = 20261130
REGULARIZATION = 1.0
MAX_ITERATIONS = 600
TRAINING_DEPENDENCIES = ("scikit-learn", "numpy", "scipy", "threadpoolctl", "joblib")
TASK_ROLES = {
    "ROW": ("RESOURCE", "RESERVE", "ASSAY", "TOTAL", "HEADER", "OTHER"),
    "COLUMN": ("TONNAGE", "GRADE", "CONTENT", "CUTOFF", "CLASSIFICATION", "OTHER"),
}
GRADE_LABELS = {"GRADE_SPECIES": "grade_species", "GRADE_UNIT": "grade_unit"}
GEOMETRY_FIELDS = ("line_fraction", "x_start", "x_end", "width_fraction", "numeric_count",
                   "adjacent_numeric_count", "aligned_count")
GEOMETRY_COUNTS = {"numeric_count", "adjacent_numeric_count", "aligned_count"}
_KEYWORDS = {
    "assay", "average", "category", "classification", "combined", "concentrate", "contained", "content",
    "cut", "cutoff", "deposit", "dry", "earth", "effective", "estimate", "feed", "grade", "hole", "indicated",
    "inferred", "intercept", "jorc", "measured", "metal", "million", "mineral", "mre", "mreo", "ndpr", "off",
    "ore", "oxide", "oxides", "ppm", "probable", "proven", "rare", "recovery", "reserve", "reserves", "resource",
    "resources", "sample", "samples", "subtotal", "tonnage", "tonnes", "total", "treo", "yield",
    "kg", "kt", "mt", "bt", "percent", *(item.casefold() for item in KNOWN_OXIDE_SPECIES),
}
_WORD = re.compile(r"[\w%]+")
_LITERAL = re.compile(r"^(?P<sign>[+−-])?(?P<body>\d[\d,]*(?:\.\d+)?)(?P<unit>\W*\w*%?)$")
_SCOPE_KEYS = ("source_sha256", "family", "issuer")
_UNKNOWN_IDENTITY = {"", "unknown", "unresolved", "none", "n/a", "unbound"}
_SHA256 = re.compile("[0-9a-f]{64}")


def _normalized(text):
    return normalize("NFKC", text).casefold()


def _words(value, prefix):
    text = _normalized(value)
    words = set(_WORD.findall(text))
    flags = {f"{prefix}:{word}": 1.0 for word in _KEYWORDS & words}
    flags.update({
        f"{prefix}:percent_symbol": float("%" in text),
        f"{prefix}:grade_cutoff_pattern": float(bool(re.search(r"\bcut\W*off\b", text))),
        f"{prefix}:fractional_mass_unit": float(bool(re.search(r"\b(?:g|kg)\s*/\s*t\b", text))),
    })
    return flags


def _literal_flags(value):
    match = _LITERAL.fullmatch(value.strip())
    if not match:
        return {"literal:numeric": 0.0}
    number = match.group("body")
    whole, separator, fractional = number.partition(".")
    return {
        "literal:numeric": 1.0, "literal:signed": float(match.group("sign") is not None),
        "literal:integer_digits": min(len(whole.replace(",", "")), 12) / 12,
        "literal:decimals": min(len(fractional), 8) / 8,
        "literal:has_decimal": float(bool(separator)), "literal:thousands": float("," in whole),
        **_words(match.group("unit"), "literal_unit"),
    }


def features(instance):
    """Use only original geometry, lexical context and numeric token form."""
    geometry = instance["geometry"]
    measures = {}
    for key in GEOMETRY_FIELDS:
        value = geometry.get(key)
        if value is None:
            continue
        if type(value) not in {int, float} or not isfinite(value) or value < 0:
            raise ValueError("Table role features require finite nonnegative original geometry")
        if key in GEOMETRY_COUNTS:
            value = min(value, 32) / 32
        elif value > 1:
            raise ValueError("Table role positions must be normalized original geometry")
        measures[f"geometry:{key}"] = value
    adjacent = instance["adjacent_rows"]
    return {
        **measures,
        **_words(instance["header"], "heading"),
        **_words(instance["caption"], "caption"),
        **_words(instance["literal"], "literal_text"),
        **_words(" ".join(adjacent), "neighbor"),
        **_literal_flags(_normalized(instance["literal"])),
    }


def _identity(value):
    text = _normalized(value)
    return " ".join(re.findall(r"[\w]+", text))


def audit_partitions(instances):
    """Reject any exact document, family or issuer represented in both splits."""
    seen, partitions = set(), {part: {key: set() for key in _SCOPE_KEYS} for part in ("TRAIN", "HOLDOUT")}
    for row in instances:
        task, partition, name = row["task"], row["partition"], row["instance_id"]
        if name in seen or task not in TASK_ROLES or row["role"] not in TASK_ROLES[task] or partition not in partitions:
            raise ValueError("Table role corpus has a repeated instance or invalid role or split")
        if not _SHA256.fullmatch(row["source_sha256"]) or type(row["physical_page"]) is not int or row["physical_page"] < 1:
            raise ValueError("Table role corpus needs a real original SHA and physical page")
        scope = tuple(row[key] for key in _SCOPE_KEYS)
        if any(not isinstance(identity, str) or _identity(identity) in _UNKNOWN_IDENTITY for identity in scope):
            raise ValueError("Table role corpus cannot prove an unknown document family or issuer is disjoint")
        if partition == "TRAIN" and row.get("provenance", {}).get("frozen_holdout") is True:
            raise ValueError("Frozen annotations must stay in the table role holdout")
        seen.add(name)
        for key, identity in zip(_SCOPE_KEYS, scope, strict=True):
            partitions[partition][key].add(_identity(identity))
    overlapping = {key: sorted(partitions["TRAIN"][key] & partitions["HOLDOUT"][key]) for key in _SCOPE_KEYS}
    if any(overlapping.values()):
        raise ValueError(f"Table role training/evaluation leakage: {overlapping}")
    return {"sha_family_and_issuer_overlap": overlapping,
            "groups": {part: {key: len(items) for key, items in groups.items()} for part, groups in partitions.items()}}


def downstream_split_readback(instances, cells):
    """Measure training overlap separately for source-led recovery cases."""
    training = [row for row in instances if row["partition"] == "TRAIN"]
    targets = [item for row in cells for item in row["candidates"]]
    results = {}
    for key in _SCOPE_KEYS:
        train_ids = {_identity(row[key]) for row in training}
        known = {_identity(item[key]) for item in targets if item.get(key)} - _UNKNOWN_IDENTITY
        results[key] = {"overlap": sorted(train_ids & known), "known_downstream_groups": len(known)}
    return results


def fit_coefficients(rows):
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits

    counts = Counter(role for _, role in rows)
    if len(counts) < 2:
        return None
    vectors = DictVectorizer(sort=True)
    matrix = vectors.fit_transform([values for values, _ in rows])
    classifier = LogisticRegression(
        solver="lbfgs", random_state=SEED, class_weight="balanced", C=REGULARIZATION, max_iter=MAX_ITERATIONS,
    )
    with threadpool_limits(limits=1):
        classifier.fit(matrix, [role for _, role in rows])
    return {
        "classes": list(classifier.classes_), "features": list(vectors.feature_names_),
        "weight_rows_hex": [[float(weight).hex() for weight in row] for row in classifier.coef_],
        "intercept_hex": [float(weight).hex() for weight in classifier.intercept_],
        "training_label_counts": dict(sorted(counts.items())), "iterations": int(max(classifier.n_iter_)),
    }


def _target(row, task, baseline=False):
    if task in TASK_ROLES:
        return row.get("lexical_baseline") if baseline else row["role"]
    detail = GRADE_LABELS[task]
    return row.get("provenance", {}).get(f"lexical_{detail}" if baseline else detail)


def _task_rows(instances, task, partition):
    select = task if task in TASK_ROLES else "COLUMN"
    return [row for row in instances if row["task"] == select and row["partition"] == partition
            and (task in TASK_ROLES or row["role"] == "GRADE" and _target(row, task))]


def fit_model(instances):
    """Train one interpretable model per supported row/column role or grade detail."""
    audit_partitions(instances)
    order = sorted(instances, key=lambda row: row["instance_id"])
    trained = {task: fit_coefficients([(features(row), _target(row, task)) for row in _task_rows(order, task, "TRAIN")])
               for task in (*TASK_ROLES, *GRADE_LABELS)}
    return {
        "schema": MODEL_VERSION, "feature_version": FEATURE_VERSION, "seed": SEED, "solver": "lbfgs",
        "regularization_C": REGULARIZATION, "max_iterations": MAX_ITERATIONS, "training_threads": 1,
        "libraries": {name: version(name) for name in TRAINING_DEPENDENCIES}, "tasks": trained,
    }


def class_scores(coefs, values):
    indexed = tuple((i, values[name]) for i, name in enumerate(coefs["features"]) if name in values)
    scores = [float.fromhex(intercept) + fsum(float.fromhex(weights[i]) * value for i, value in indexed)
              for weights, intercept in zip(coefs["weight_rows_hex"], coefs["intercept_hex"], strict=True)]
    classes = coefs["classes"]
    if len(classes) == 2 and len(scores) == 1:
        scores = [0.0, scores[0]]
    if len(classes) != len(scores):
        raise ValueError("Table role logistic classifier has inconsistent class weights")
    return scores


def predict(model, row, task=None):
    """Evaluate the plain-data coefficients without Python object deserialization."""
    if model["schema"] != MODEL_VERSION or model["feature_version"] != FEATURE_VERSION:
        raise ValueError("Unsupported table role model or feature version")
    if (coefs := model["tasks"].get(task or row["task"])) is None:
        return None
    scores = class_scores(coefs, features(row))
    index = max(range(len(scores)), key=scores.__getitem__)
    scaled = [exp(value - scores[index]) for value in scores]
    return {"role": coefs["classes"][index], "score": format(scaled[index] / fsum(scaled), ".10f")}


def propose(model, instance):
    """Return an experimental role and any separately trained grade detail."""
    guess = predict(model, instance)
    if not guess or instance["task"] != "COLUMN" or guess["role"] != "GRADE":
        return guess
    return {**guess, "grade_detail": {
        field: predict(model, instance, task) for task, field in GRADE_LABELS.items()
    }}


def _metric(truth, predicted, label):
    tp = sum(actual == label and guess == label for actual, guess in zip(truth, predicted, strict=True))
    fp = predicted.count(label) - tp
    fn = truth.count(label) - tp
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn, "support": tp + fn, "precision": precision, "recall": recall,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}


def evaluate(model, instances):
    """Compare model and actual lexical rule on the exact same independent cases."""
    output, scores = [], {}
    for task in (*TASK_ROLES, *GRADE_LABELS):
        training = _task_rows(instances, task, "TRAIN")
        holdout = sorted(_task_rows(instances, task, "HOLDOUT"), key=lambda row: row["instance_id"])
        truth = [_target(row, task) for row in holdout]
        rules = [_target(row, task, baseline=True) for row in holdout]
        learned = [predict(model, row, task) for row in holdout]
        guessed = [answer["role"] if answer else None for answer in learned]
        labels = TASK_ROLES.get(task) or sorted({label for label in (*truth, *rules, *guessed) if label is not None})
        scores[task] = {
            "train_instances": len(training), "holdout_instances": len(holdout),
            "training_label_counts": dict(sorted(Counter(_target(row, task) for row in training).items())),
            "holdout_label_counts": dict(sorted(Counter(truth).items())),
            "model_status": "EVALUATED" if model["tasks"][task] is not None and holdout else "BLOCKED",
            "rule_predictions": sum(item is not None for item in rules),
            "model_predictions": sum(item is not None for item in guessed),
            "rule": {label: _metric(truth, rules, label) for label in labels},
            "model": {label: _metric(truth, guessed, label) for label in labels},
        }
        for instance, expected, rule, learned_value in zip(holdout, truth, rules, learned, strict=True):
            output.append({"instance_id": instance["instance_id"], "task": task, "expected": expected,
                           "original_source_sha256": instance["source_sha256"], "physical_page": instance["physical_page"],
                           "rule_role": rule, "model": learned_value})
    return scores, output


def _archive(out, cas, name, body):
    (out / name).write_bytes(body)
    return cas.put(body)


def _json(value):
    return (canonical_json(value) + "\n").encode()


def run_experiment(labeled, targets, out, store, *, assess, code_commit):
    """Seal replayable prediction evidence and keep all results in the experiment."""
    if not re.fullmatch("[0-9a-f]{40}", code_commit):
        raise ValueError("A table role model requires an exact code commit")
    labeled_bytes, target_bytes = Path(labeled).read_bytes(), Path(targets).read_bytes()
    rows, cells = ([json.loads(line) for line in content.splitlines() if line.strip()]
                   for content in (labeled_bytes, target_bytes))
    leakage = audit_partitions(rows)
    downstream_split = downstream_split_readback(rows, cells)
    start = perf_counter()
    model = fit_model(rows)
    trained = perf_counter()
    scores, predictions = evaluate(model, rows)
    downstream, trials = assess(model, cells)
    tested = perf_counter()
    precision = [scores["ROW"][method]["RESOURCE"]["precision"] for method in ("rule", "model")]
    precision_target = all(value is not None for value in precision) and precision[1] >= precision[0]
    downstream_target = downstream["existing_science_gates_executed"] and downstream["model_passed"] > downstream["rule_passed"]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("A table role model experiment needs an empty output directory")
    cas = ContentStore(store)
    artifacts = {name: _archive(out, cas, name, payload) for name, payload in {
        "model.json": _json(model), "labeled_instances.jsonl.gz": gzip.compress(labeled_bytes, mtime=0),
        "downstream_instances.jsonl.gz": gzip.compress(target_bytes, mtime=0),
        "holdout_predictions.jsonl.gz": gzip.compress(b"".join(map(_json, predictions)), mtime=0),
        "downstream_trials.jsonl.gz": gzip.compress(b"".join(map(_json, trials)), mtime=0),
    }.items()}
    science = {
        "schema": "table-role-model-experiment-v1", "code_commit": code_commit, "candidate_only": True,
        "labeled_input_sha256": sha256(labeled_bytes).hexdigest(), "downstream_input_sha256": sha256(target_bytes).hexdigest(),
        "artifacts": artifacts, "split": leakage, "held_out_scores": scores, "downstream": downstream,
        "downstream_split_readback": downstream_split,
        "resource_precision_matches_or_beats_rule": precision_target, "downstream_gain_measured": downstream_target,
        "candidate_path_ready": precision_target and downstream_target,
    }
    science_sha = _archive(out, cas, "experiment.json", _json(science))
    timing = {"training_seconds": trained - start, "evaluation_seconds": tested - trained,
              "peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss, "experiment_cas_sha256": science_sha}
    (out / "cost.json").write_bytes(_json(timing))
    return {**science, "timing": timing}
