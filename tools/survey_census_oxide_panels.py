"""Locate paired oxide headers in pinned Census originals for independent review."""

from argparse import ArgumentParser
from collections import defaultdict
from gzip import compress, decompress
from itertools import pairwise
import json
from pathlib import Path
import re
import sys
from time import monotonic
import unicodedata

from au_ree_v3.comparability import MAGNET_OXIDE_SPECIES
from au_ree_v3.documents import DocumentCache
from au_ree_v3.observations import NUMBER
from au_ree_v3.resource_statement_text import is_mineral_resource_statement
from au_ree_v3.resource_table_binding import is_numbered_table_caption
from au_ree_v3.sources import ContentStore


# A short window allows split header bands while retaining the physical line numbers.
_RESOURCE = re.compile(r"\b(?:Mineral Resource|JORC|cut[- ]off|Resource Estimate|TREO|REO)\b", re.I)
_ROW = re.compile(r"^\s*(?:Total(?:\s+Resource)?|Measured|Indicated|Inferred|Meas|Ind|Inf|M\+I)(?:\s|$)", re.I)
_UNITS = re.compile(r"\b(?:ppm|kg/t|Mt|kt|tonnes?|grade)\b|%", re.I)
_MAGNET_LABEL = re.compile(r"\b(?:MREOs?(?:\d{1,2})?|(?:permanent\s+)?magnet(?:ic)?\s+"
                           r"rare[\s-]+earth\s+oxides?|(?:total\s+)?(?:permanent\s+)?magnet(?:ic)?\s+REOs?)\b", re.I)
_RESOURCE_CAPTION = re.compile(r"\b(?:mineral resource|resource estimate)\b", re.I)
_CAPTION_CLASS = re.compile(r"\b(?:Measured|Indicated|Inferred)\b", re.I)
_RESERVE_HEADING = re.compile(r"^\s*(?:Company\s+)?Ore Reserves?(?:\b|\d)", re.I)
_PAIRED_ROW = re.compile(
    r"^\s*(?:[\w–-]+(?:\s+[\w–-]+){0,2}(?:\s*\(\d+\))?\s+)?"
    r"(?:Grand\s+Total|Total(?:\s+Resources?)?|Measured|Indicated|Inferred|Meas|Ind|Inf|M\+I)\s+"
    rf"(?={NUMBER}%?\s+{NUMBER}%?(?:\s|$))",
    re.I,
)
_PPM_UNITS = re.compile(r"\(\s*ppm\s*\)", re.I)
_NUMERIC_ROW = re.compile(rf"\s*(?:{NUMBER}\s+){{3,}}{NUMBER}\s*\Z")
_PAIRS = {
    "hree_dytb": (("Dy2O3", "Tb4O7"), r"dysprosium\s*(?:\(Dy\)\s*)?(?:[+&/]|and)\s*terbium|"
                                     r"Dy\s*[-–+&/]?\s*Tb|Tb\s*[-–+&/]?\s*Dy"),
    "ndpr": (("Nd2O3", "Pr6O11"), r"neodymium\s*(?:\(Nd\)\s*)?(?:[+&/]|and)\s*praseodymium|"
                                  r"Nd\s*[-–+&/]?\s*Pr|Pr\s*[-–+&/]\s*Nd"),
}


def _reject_network(event, _):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("The original-document survey is offline")


def _oxide_pattern(formula):
    particles = re.findall(r"[A-Za-z]+|\d+", formula)
    return re.compile(r"\b" + r"\s*".join(particles) + r"\b", re.I)


_MAGNET_MEMBERS = tuple(map(_oxide_pattern, MAGNET_OXIDE_SPECIES))


def _reported_pair_pattern(names, left, right):
    join = r"\s*(?:\+|&|/|and)\s*"
    formulas = [f"{a.pattern}{join}{b.pattern}" for a, b in ((left, right), (right, left))]
    return re.compile(rf"\b(?:{names}|{'|'.join(formulas)})\b", re.I)


def magnet_panel_positions(lines):
    """Find native resource rows near a group header or all four printed oxide headers."""
    labels = [{i for i, line in enumerate(lines) if member.search(line)} for member in _MAGNET_MEMBERS]
    numeric = re.compile(r"\d+(?:[.,]\d+)*")
    for index, line in enumerate(lines):
        # Assign an unlabelled quartet to its first printed member to avoid duplicate bands.
        band = range(index, index + 7)
        quartet = any(index in matching for matching in labels) and all(not matches.isdisjoint(band) for matches in labels)
        prior = " ".join(lines[max(index - 1, 0):index + 1])
        following = lines[index + 1] if index + 1 < len(lines) else ""
        declared = bool(_MAGNET_LABEL.search(line) or (_MAGNET_LABEL.search(f"{line} {following}")
                        and not _MAGNET_LABEL.search(following) and not _MAGNET_LABEL.search(prior)))
        if not (declared or quartet):
            continue
        first, stop = max(0, index - 12), min(len(lines), index + 36)
        panel = " ".join(lines[first:stop])
        if not _RESOURCE.search(panel) or not _UNITS.search(panel):
            continue
        rows = [i + 1 for i in range(first, stop)
                if _ROW.search(lines[i]) and len(numeric.findall(" ".join(lines[i:i + 2]))) >= 2]
        if rows:
            yield index, first, stop, rows, "reported magnet group lead" if declared else "co-located quartet headers"


def _stacked_oxide_panel(lines):
    """Locate caption-classified resource panels whose oxide headers span many lines."""
    captions = [index for index, line in enumerate(lines) if is_numbered_table_caption(line)]
    for start, end in pairwise((*captions, len(lines))):
        if not _RESOURCE_CAPTION.search(lines[start]) or not _CAPTION_CLASS.search(lines[start]):
            continue
        for units in range(start + 1, end - 1):
            if len(_PPM_UNITS.findall(lines[units])) < len(_MAGNET_MEMBERS) or not _NUMERIC_ROW.fullmatch(lines[units + 1]):
                continue
            headings = [i for i in range(start + 1, units) if any(member.search(lines[i]) for member in _MAGNET_MEMBERS)]
            if headings and all(any(member.search(lines[i]) for i in headings) for member in _MAGNET_MEMBERS):
                yield headings[0], start, units + 2, [units + 2], "stacked oxide headers with caption classification"
            break


def paired_classification_rows(lines, heading, last):
    """Locate numeric stubs in the header's own panel, including domain-prefixed classes."""
    boundaries = [i for i, line in enumerate(lines[:last])
                  if is_numbered_table_caption(line) or _RESERVE_HEADING.match(line)]
    start = max((i for i in boundaries if i <= heading), default=None)
    stop = min((i for i in boundaries if i > heading), default=last)
    if start is not None and (_RESERVE_HEADING.match(lines[start]) or not is_mineral_resource_statement(lines[start])):
        return []
    return [index + 1 for index in range(heading + 1, stop) if _PAIRED_ROW.match(lines[index])]


def panel_positions(document, column, *, reported_pair_only=False):
    """Yield candidate native locators and identify pages without native text."""
    positions, empty = [], []
    if column != "magnet_reo":
        species, names = _PAIRS[column]
        left, right = map(_oxide_pattern, species)
        group = _reported_pair_pattern(names, left, right)
    for page, native in enumerate(document.pages, 1):
        if not native.strip():
            empty.append(page)
            continue
        original = native.splitlines()
        lines = [unicodedata.normalize("NFKC", line) for line in original]
        if column == "magnet_reo":
            standard = list(magnet_panel_positions(lines))
            seen_rows = {row for position in standard for row in position[3]}
            followups = (position for position in _stacked_oxide_panel(lines) if position[3][0] not in seen_rows)
            positions.extend({"source_sha256": document.source_sha256, "physical_page": page,
                              "header_line": index + 1, "heading": original[index].strip(),
                              "witness_lines": [first + 1, stop], "classification_rows": rows, "kind": kind}
                             for index, first, stop, rows, kind in (*standard, *followups))
            continue
        right_lines = {index for index, line in enumerate(lines) if right.search(line)}
        for index, line in enumerate(lines):
            co_located = (not reported_pair_only and left.search(line)
                          and not right_lines.isdisjoint(range(index - 2, index + 3)))
            combined = group.search(line) and _UNITS.search(" ".join(lines[max(0, index - 1):index + 3]))
            if not (co_located or combined):
                continue
            first, last = max(0, index - 10), min(len(lines), index + 32)
            panel = lines[first:last]
            if not _RESOURCE.search(" ".join(panel)):
                continue
            rows = paired_classification_rows(lines, index, last)
            if rows or combined:
                positions.append({"source_sha256": document.source_sha256, "physical_page": page,
                                  "header_line": index + 1, "heading": original[index].strip(),
                                  "witness_lines": [first + 1, last], "classification_rows": rows,
                                  "kind": "co-located native species headers" if co_located else "reported paired label lead"})
    return positions, empty


def survey(census, ledger, documents, store, column, *, reported_pair_only=False):
    names = {project["project_id"]: project["name"] for project in census["projects"]}
    targets = {row[0] for row in ledger["rows"] if row[1] == column and row[3] != "PRESENT"}
    cache = DocumentCache()
    files, empty_pages = {}, {}
    sources, locations = defaultdict(list), defaultdict(list)
    for digest, source in sorted(documents.items()):
        projects = sorted(targets.intersection(source["assigned_projects"]))
        if not projects:
            continue
        document = cache.pdf(store.read(digest), digest)
        files[digest] = {"pages": len(document.pages), "project_ids": projects}
        positions, empty = panel_positions(document, column, reported_pair_only=reported_pair_only)
        if empty:
            empty_pages[digest] = empty
        for project in projects:
            sources[project].append(digest)
            locations[project].extend(positions)
    return {"candidate_id": census["candidate_id"], "cutoff": ledger["cutoff"], "document_set": files,
            "empty_native_pages": empty_pages,
            "cells": {pid: {"project_name": names[pid], "reviewed_sha256": sources[pid],
                            "candidate_positions": locations[pid]} for pid in sorted(targets)}}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--census", required=True, type=Path)
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--source-audit", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--column", required=True, choices=(*_PAIRS, "magnet_reo"))
    parser.add_argument("--reported-pair-only", action="store_true",
                        help="Locate paired labels and formulas without counting co-located individual oxide headers.")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.reported_pair_only and args.column not in _PAIRS:
        parser.error("--reported-pair-only requires a paired oxide column")
    sys.addaudithook(_reject_network)
    start = monotonic()
    census = json.loads(args.census.read_bytes())
    ledger = json.loads(decompress(args.ledger.read_bytes()))
    documents = json.loads(decompress(args.source_audit.read_bytes()))["documents"]
    result = survey(census, ledger, documents, ContentStore(args.assets), args.column,
                    reported_pair_only=args.reported_pair_only)
    payload = json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    args.out.write_bytes(compress(payload, mtime=0))
    cells, files = result["cells"], result["document_set"]
    print(json.dumps({"projects": len(cells), "pdfs": len(files), "pdf_pages": sum(d["pages"] for d in files.values()),
                      "empty_native_pages": sum(len(pages) for pages in result["empty_native_pages"].values()),
                      "locations": sum(len(cell["candidate_positions"]) for cell in cells.values()),
                      "located_projects": sum(bool(cell["candidate_positions"]) for cell in cells.values()),
                      "seconds": round(monotonic() - start, 3)}))


if __name__ == "__main__":
    main()
