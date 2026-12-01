"""Locate engine-rejected transcripts in the frozen training corpus."""

from collections import Counter, defaultdict
from contextlib import ExitStack
import json
from pathlib import Path
from tarfile import open as open_tar
from unicodedata import name

from .ocr_model_benchmark import LineAssets, load_corpora
from .sources import ContentStore

_FAILURE = "Encoding of string failed! Failure bytes: "
_TRANSCRIPTION = "Can't encode transcription: '"
_UNITS = frozenset("µμ‰‱°℃℉")


def _failure_events(lines):
    for index, line in enumerate(lines):
        if not line.startswith(_FAILURE):
            continue
        suffix = bytes.fromhex(line.removeprefix(_FAILURE)).decode("utf-8")
        record = lines[index + 1]
        if not record.startswith(_TRANSCRIPTION) or not record.endswith("' in language ''"):
            raise ValueError("Rejected code point has no matching logged transcript")
        literal = record.removeprefix(_TRANSCRIPTION).removesuffix("' in language ''")
        if not suffix or not literal.endswith(suffix):
            raise ValueError("Tesseract reported bytes outside the logged transcript")
        yield index + 1, literal, suffix[0]


def _character_kind(char):
    description = name(char, "")
    if description.startswith("SUBSCRIPT ") and char.isdigit():
        return "CHEMICAL_SUBSCRIPT_DIGIT"
    if description.startswith("SUPERSCRIPT "):
        return "SUPERSCRIPT"
    return "UNIT_SYMBOL" if char in _UNITS else "OTHER"


def rejected_training_lines(archive_path, manifest, assets_path, training_cas):
    with open_tar(archive_path) as archive:
        receipt = json.load(archive.extractfile("train-a.json"))
    pairs, manifests = load_corpora([manifest])
    if set(manifests.values()) != set(receipt["training_corpora"].values()):
        raise ValueError("Training audit manifest differs from frozen R87")
    log = ContentStore(Path(training_cas)).read(receipt["training_log_sha256"]).decode("utf-8")
    pair_index = {(p["image_sha256"], p["text_sha256"]): p for p in pairs if p["partition"] == "train"}
    sources = defaultdict(list)
    with ExitStack() as stack:
        assets = LineAssets(stack, [assets_path])
        for sample in receipt["training_samples"]:
            key = sample["image_sha256"], sample["text_sha256"]
            literal = assets.read(key[1]).decode("utf-8").strip()
            pair = pair_index[key]
            sources[literal].append({field: pair[field] for field in ("source_sha256", "physical_page", "bbox",
                                                                      "family_ids", "image_sha256", "text_sha256")})
    rows = []
    for index, literal, char in _failure_events(log.splitlines()):
        points = sources[literal]
        if not points:
            raise ValueError("Failed transcript was not found in pinned training samples")
        rows.append({"log_line": index, "transcript": literal, "first_unsupported": char,
                     "code_point": f"U+{ord(char):04X}", "unicode_name": name(char, "UNNAMED"),
                     "occurrences": literal.count(char), "category": _character_kind(char),
                     "attribution": "UNIQUE" if len(points) == 1 else "SAME_TRANSCRIPT_MULTIPLE_SAMPLES",
                     "source_matches": points})
    if len(rows) != 108:
        raise ValueError(f"Frozen R87 rejected-line population changed: {len(rows)}")
    counts = Counter(row["code_point"] for row in rows)
    occurrences = Counter()
    for row in rows:
        occurrences[row["code_point"]] += row["occurrences"]
    return {"schema": "ocr-rejected-line-audit-v1", "training_log_sha256": receipt["training_log_sha256"],
            "training_manifest_sha256": next(iter(manifests.values())), "training_samples": len(receipt["training_samples"]),
            "starting_model_sha256": receipt["starting_model_sha256"], "rejected_lines": len(rows),
            "categories": dict(Counter(row["category"] for row in rows)),
            "source_attribution": dict(Counter(row["attribution"] for row in rows)),
            "first_unsupported_lines_by_code_point": dict(counts),
            "first_unsupported_occurrences_by_code_point": dict(occurrences), "rows": rows}
