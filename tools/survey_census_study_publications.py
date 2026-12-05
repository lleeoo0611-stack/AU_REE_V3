"""Record exact study locations, including study labels wrapped over PDF lines."""

from argparse import ArgumentParser
from collections import defaultdict
from gzip import compress
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import monotonic
import unicodedata

from au_ree_v3.census_historical_studies import original_study_locations
from au_ree_v3.development import DATED_STUDY_POLICY_V2, STUDY_STAGES, dated_study_policy_definition, study_results_released
from au_ree_v3.documents import DocumentCache
from au_ree_v3.sources import ContentStore

_WRAPPED_LABEL = re.compile(
    r"\b(?:pre\s*[-–]?\s*feasibility|definitive\s+feasibility|bankable\s+feasibility|scoping)\s+stud(?:y|ies)\b",
    re.I,
)
_ROLE = re.compile(r"\b(?:results?|outcomes?|complete\w*|releas\w*|finish\w*|confirm\w*|publish\w*|NPV|IRR)\b", re.I)


_COMPLETION_LEADS = {
    stage: re.compile(
        rf"\b(?:{label})(?:\s*\({stage}\))?\s+"
        r"(?:is complete|(?:has been|was|were) completed)\b"
        r"(?!\s+(?:only|except|subject to|pending|for another))", re.I,
    )
    for stage, label in {
        **dated_study_policy_definition(DATED_STUDY_POLICY_V2)["stage_patterns"],
        "BFS": r"(?:bankable feasibility study|BFS)",
    }.items()
}


def study_completion_locations(document):
    """Find explicit completion clauses for source review, without establishing a publishable event."""
    for page, text in enumerate(document.pages, 1):
        for line, words in enumerate(text.splitlines(), 1):
            quote = " ".join(words.split())
            normalized = unicodedata.normalize("NFKC", quote)
            for stage, pattern in _COMPLETION_LEADS.items():
                for match in pattern.finditer(normalized):
                    yield {"page": page, "line": line, "quote": quote, "stage": stage,
                           "matched_clause": match[0], "evidence_role": "COMPLETION_CLAUSE_LEAD"}


def reject_network(event, _):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("The study evidence audit reads exact offline originals")


def wrapped_study_locations(document):
    """Record split labels as leads without asserting a study or Project scope."""
    for page, native in enumerate(document.pages, 1):
        lines = [" ".join(line.split()) for line in native.splitlines()]
        for index, (first, second) in enumerate(zip(lines, lines[1:])):
            if not first or not second or _WRAPPED_LABEL.search(first) or _WRAPPED_LABEL.search(second):
                continue
            quote = unicodedata.normalize("NFKC", f"{first} {second}")
            if not _WRAPPED_LABEL.search(quote):
                continue
            start, end = max(0, index - 2), min(len(lines), index + 5)
            context = " ".join(line for line in lines[start:end] if line)
            if not _ROLE.search(context):
                continue
            normalized = re.sub(r"\bpre\s*[-–]\s*(?=feasibility)", "pre-", unicodedata.normalize("NFKC", context), flags=re.I)
            yield {"page": page, "start_line": index + 1, "end_line": index + 2,
                   "quote": f"{first} {second}", "context": context, "context_lines": [start + 1, end],
                   "recognized_stage_roles": [stage for stage in sorted(STUDY_STAGES)
                                              if study_results_released(stage, normalized, policy=DATED_STUDY_POLICY_V2)]}


def scan_studies(worklist, originals, extras):
    cache = DocumentCache()
    supplemental = set(worklist["supplemental_sha256s"])
    scope_by_source = defaultdict(list)
    for row in worklist["cells"]:
        for digest in row["fixed_read_set_sha256"]:
            scope_by_source[digest].append(row["project_id"])
    documents = {}
    for digest, projects in sorted(scope_by_source.items()):
        store = extras if digest in supplemental else originals
        document = cache.pdf(store.read(digest), digest)
        documents[digest] = {
            "pages": len(document.pages), "project_ids": sorted(projects),
            "empty_native_pages": [page for page, text in enumerate(document.pages, 1) if not text.strip()],
            "native_locations": list(original_study_locations(document)),
            "wrapped_locations": list(wrapped_study_locations(document)),
            "completion_clauses": list(study_completion_locations(document)),
        }
    return {"cutoff": worklist["cutoff"], "base_commit": worklist["base_commit"],
            "documents": documents, "cells": worklist["cells"]}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--worklist", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--supplemental-assets", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    sys.addaudithook(reject_network)
    start = monotonic()
    worklist = args.worklist.read_bytes()
    result = scan_studies(json.loads(worklist), ContentStore(args.assets), ContentStore(args.supplemental_assets))
    result["worklist_sha256"] = sha256(worklist).hexdigest()
    args.out.write_bytes(compress(json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    documents = result["documents"].values()
    print(json.dumps({"projects": len(result["cells"]), "pdfs": len(documents),
                      "pdf_pages": sum(d["pages"] for d in documents),
                      "native_locations": sum(len(d["native_locations"]) for d in documents),
                      "wrapped_locations": sum(len(d["wrapped_locations"]) for d in documents),
                      "completion_clauses": sum(len(d["completion_clauses"]) for d in documents),
                      "empty_native_pages": sum(len(d["empty_native_pages"]) for d in documents),
                      "seconds": round(monotonic() - start, 3)}))


if __name__ == "__main__":
    main()
