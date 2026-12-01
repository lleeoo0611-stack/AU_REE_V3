"""Verify an OCR benchmark resource subset against local original table captions."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo

from .contracts import canonical_json
from .ocr_benchmark import visible_lines
from .resource_table_binding import resource_heading_type
from .sources import ContentStore


RULE = "original-local-table-caption-v1"
_NUMBERED = re.compile(r"^(?:table|figure|appendix)\s+[A-Z]?\d*(?=\s|[:.–-])", re.I)
_NAMED = re.compile(
    r"^.{0,64}?\b(?:mineral resources?|ore reserves?|exploration targets?)"
    r"(?:\s+(?:estimates?|statements?|summar(?:y|ies)|tables?))?"
    r"(?:\s+(?:for|of|at|as at)\s+.{1,64}|\s*\([^)]{1,40}\))?\s*[:.––-]?$", re.I,
)
_NARRATIVE = re.compile(
    r"\b(?:refer|pursuant|announced|disclosed|reported by|will|the company|are|were|as reported)\b", re.I,
)
_NUMBER = re.compile(r"(?<!\w)\d[\d,.]*(?!\w)")


def _table_heading(line):
    if len(line.text) > 140 or _NARRATIVE.search(line.text):
        return None
    if _NUMBERED.match(line.text) or _NAMED.fullmatch(line.text):
        return resource_heading_type(line.text)
    return None


def _resource_row_caption(text_box, lines):
    """Select a locally preceding named or numbered original mineral table."""
    x0, y0, x1, _ = text_box
    local = [(line, kind) for line in lines if (kind := _table_heading(line)) is not None
             and 0 <= y0 - line.bbox[3] <= 252 and min(x1, line.bbox[2]) > max(x0, line.bbox[0])]
    if not local:
        return None
    line, kind = max(local, key=lambda item: item[0].bbox[3])
    if kind != "MINERAL_RESOURCE":
        return {"text": line.text, "bbox": line.bbox, "kind": kind}
    # Require a quantitative data line at its exact sampled original position.
    data = [row for row in lines if abs(row.bbox[1] - y0) < .6 and abs(row.bbox[0] - x0) < .6]
    if len(data) != 1 or len(_NUMBER.findall(data[0].text)) < 2:
        return None
    return {"text": line.text, "bbox": line.bbox, "kind": kind}


def _restore_captions(job):
    import pymupdf

    source_cas, digest, candidates = job
    content = ContentStore(source_cas).read(digest)
    pages = defaultdict(list)
    for pair in candidates:
        pages[pair["physical_page"]].append(pair)
    evidence = {}
    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        for number, page_rows in sorted(pages.items()):
            page = pdf[number - 1]
            words = visible_lines(page, tuple(page.rect))
            for pair in page_rows:
                evidence[pair["image_sha256"]] = _resource_row_caption(pair["text_bbox"], words)
    return evidence


def stratify_resource_corpus(*, manifest, source_cas, out_manifest, out_cas, workers=2):
    """Reclassify recorded resource candidates; preserve all image/text and split keys."""
    raw = Path(manifest).read_bytes()
    corpus = json.loads(raw)
    sources = defaultdict(list)
    for pair in corpus["pairs"]:
        if pair["resource_table"] and pair["partition"] != "fixed_holdout":
            sources[pair["source_sha256"]].append(pair)
    work = [(Path(source_cas), digest, pairs) for digest, pairs in sorted(sources.items())]
    captions = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for page_caps in pool.map(_restore_captions, work):
            captions.update(page_caps)
    outcomes = Counter()
    for pair in corpus["pairs"]:
        digest = pair["image_sha256"]
        if digest not in captions:
            continue
        caption = captions[digest]
        pair["resource_table"] = bool(caption and caption["kind"] == "MINERAL_RESOURCE")
        pair["resource_caption"] = caption
        outcomes[caption["kind"] if caption else "local-caption-unbound"] += 1
    corpus["resource_stratification"] = {
        "rule": RULE, "input_manifest_sha256": sha256(raw).hexdigest(), "outcomes": dict(outcomes),
        "scope": "expanded corpus resource candidates; fixed R85 lines and their classifications preserved",
    }
    corpus["resource_counts"] = dict(Counter(pair["partition"] for pair in corpus["pairs"] if pair["resource_table"]))
    payload = (canonical_json(corpus) + "\n").encode()
    digest = sha256(payload).hexdigest()
    Path(out_manifest).write_bytes(payload)
    with ZipFile(out_cas, "w") as archive:
        archive.writestr(ZipInfo(f"objects/{digest}"), payload)
    return {"manifest_sha256": digest, "counts": corpus["counts"],
            "resource_counts": corpus["resource_counts"], "outcomes": dict(outcomes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "source-cas", "out-manifest", "out-cas"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    print(canonical_json(stratify_resource_corpus(**vars(parser.parse_args()))))


if __name__ == "__main__":
    main()
