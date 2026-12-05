"""Locate engineering product endpoints in an exact, offline PDF read set."""

from argparse import ArgumentParser
from collections import defaultdict
from dataclasses import asdict
from gzip import compress
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import monotonic

from au_ree_v3.census_historical_studies import original_study_locations
from au_ree_v3.documents import DocumentCache, OCRConfig
from au_ree_v3.sources import ContentStore


_MATERIAL = re.compile(
    r"\b(?:heavy minerals? concentrates?|rare[- ]earths?(?: elements?)?(?: minerals?)? "
    r"(?:concentrates?|oxides?|carbonates?)|mixed (?:REE|REO)|"
    r"HMC|MRE[CO]|REMC|REEC|ferroniobium|zircon(?: concentrates?| flours?)?|ilmenite|rutile|monazite|xenotime)\b",
    re.I,
)
_ENDPOINT = re.compile(
    r"\b(?:saleable|(?:project|plant|circuit) (?:would|will) produce|"
    r"to produce|producing|products? (?:for (?:sale|offtake|export)|suite)|"
    r"(?:concentrates?|products?) (?:will be |are )?(?:shipped|trucked|exported|transported))\b",
    re.I,
)
_QUALIFIERS = {
    "TEST_OR_SAMPLE": re.compile(r"\b(?:bench[- ]scale|pilot|testwork|test work|trial|samples?)\b", re.I),
    "TRANSPORT_OR_UPGRADING": re.compile(r"\b(?:trucked|transport(?:ed|ation)?|shipp?ed|downstream|further processing)\b", re.I),
    "POTENTIAL_OR_OPTION": re.compile(r"\b(?:potential|conceptual|investigat\w*|optional(?:ity)?|could|proposed)\b", re.I),
}


def product_locations(native):
    """Keep the product text and its immediate endpoint context as review leads."""
    lines = [" ".join(line.split()) for line in native.splitlines()]
    for index, line in enumerate(lines):
        if not _MATERIAL.search(line):
            continue
        start, end = max(0, index - 1), min(len(lines), index + 3)
        context = " ".join(segment for segment in lines[start:end] if segment)
        if _ENDPOINT.search(context):
            yield {"line": index + 1, "quote": line, "context": context,
                   "context_lines": [start + 1, end],
                   "context_flags": [label for label, pattern in _QUALIFIERS.items() if pattern.search(context)]}


def survey_products(worklist, store, ocr):
    cache = DocumentCache()
    projects_by_source = defaultdict(set)
    for cell in worklist["cells"]:
        for digest in cell["fixed_read_set_sha256"]:
            projects_by_source[digest].add(cell["project_id"])
    documents = {}
    for digest, projects in sorted(projects_by_source.items()):
        document = cache.pdf(store.read(digest), digest, ocr=ocr)
        documents[digest] = {
            "project_ids": sorted(projects), "pages": len(document.pages),
            "empty_native_pages": [index for index, page in enumerate(document.pages, 1) if not page.strip()],
            "native_locations": [
                {"page": index, **location}
                for index, page in enumerate(document.pages, 1) for location in product_locations(page)
            ],
            "study_locations": list(original_study_locations(document)),
            "ocr_pages": [
                {"page": page.page, "status": page.status, "reason": page.reason,
                 "text_sha256": sha256((page.text or "").encode()).hexdigest(),
                 "runtime": asdict(page.runtime) if page.runtime else None,
                 "locations": list(product_locations(page.text or ""))}
                for page in document.ocr_pages
            ],
        }
    return {"cutoff": worklist["cutoff"], "base_commit": worklist["base_commit"],
            "cells": worklist["cells"], "documents": documents}


def reject_network(event, _):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("The product evidence survey reads exact offline originals")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--worklist", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--ocr-model", required=True, type=Path)
    parser.add_argument("--ocr-model-sha256", required=True)
    args = parser.parse_args()
    sys.addaudithook(reject_network)
    start = monotonic()
    if sha256(args.ocr_model.read_bytes()).hexdigest() != args.ocr_model_sha256:
        raise ValueError("The OCR model differs from the pinned SHA")
    worklist = args.worklist.read_bytes()
    result = survey_products(json.loads(worklist), ContentStore(args.assets), OCRConfig(args.ocr_model))
    result["worklist_sha256"] = sha256(worklist).hexdigest()
    args.out.write_bytes(compress(json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    documents = result["documents"].values()
    print(json.dumps({"projects": len(result["cells"]), "pdfs": len(documents),
                      "pdf_pages": sum(row["pages"] for row in documents),
                      "native_locations": sum(len(row["native_locations"]) for row in documents),
                      "ocr_pages": sum(len(row["ocr_pages"]) for row in documents),
                      "seconds": round(monotonic() - start, 3)}))


if __name__ == "__main__":
    main()
