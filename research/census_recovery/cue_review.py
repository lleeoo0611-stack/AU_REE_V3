"""Reread routed evidence from verified PDF bytes. Positions are hints, never selections."""

from collections import defaultdict
import gzip
import json
import re
import subprocess
import unicodedata

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.sources import ContentStore
from research.census_recovery.layout_review import bands, numbers

FIELDS = {
    "latest_study": r"scoping|feasibility|study|DFS|BFS|PFS|PEA",
    "planned_start": r"production|operational|ramp.up|commissioning|commenc|first ore|construction",
    "product": r"product|concentrate|carbonate|mixed rare|MREC|oxide",
    "forecast_annual_output": r"per annum|annual|per year|tpa|/y|/a",
    "deposit_type": r"clay|ionic|saprolite|carbonatite|laterit|pegmatit|mineralisation|vein|sand|gneiss",
    "development_stage": r"feasibility|scoping|production|drill|develop|mine|exploration|construction",
    "tenements": r"licen|tenement|lease|\b(?:EL|E|P|M|ML)\s?\d",
    "coordinates": r"northing|easting|datum|WGS|GDA|longitude|latitude",
    "listing": r"ASX|listed|ticker",
    "issuer_website": r"www\.|https?://|\.com",
    "latest_announcement": r"20[012]\d|ASX|announcement",
}
RESOURCE = r"resource|JORC|measured|indicated|inferred|TREO|MREO|cut.off|reserve"
CONTEXT = re.compile(r"(?i)inferred|indicated|measured|total|reserve|concentrate|whole ore|heavy mineral|TREO|MREO|cut.off|ppm|\bMt\b|%|\btable\b|^notes?\b")
PATTERNS = {k: re.compile(v, re.I) for k, v in FIELDS.items()}
DEFAULT = re.compile(RESOURCE, re.I)


def ledger_rows(store, routing):
    raw = store.read(routing["ledger"])
    rows = json.loads(gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw)
    by_key = {(x["project_id"], x["column_id"]): x for x in rows if not x["added"]}
    tasks = [x for x in routing["cells"] if not x["added"]]
    if len(by_key) != len(tasks) or len(rows) != len(routing["cells"]):
        raise ValueError("incomplete routing")
    for x in tasks:
        row = by_key[x["project_id"], x["column_id"]]
        if x["decision"] != row["recheck"]["evidence"]["decision"]:
            raise ValueError("unbound cell")
    return by_key


def requests(rows, lengths):
    """A scalar signal counts hits, it is NOT a page number. Read the whole document."""
    targets = defaultdict(lambda: defaultdict(set))
    for (_, field), row in rows.items():
        for h, marks in row["recheck"]["evidence"]["signals"]:
            for mark in range(1, lengths[h]+1) if isinstance(marks, int) else marks:
                n = mark[0] if isinstance(mark, list) else mark
                if type(n) is not int or not 1 <= n <= lengths[h]:
                    raise ValueError("invalid printed page")
                targets[h][n].add(field)
    return targets


def find_line(field, lines, norm):
    if field.startswith("el_"):
        target = field[3:].lower()
        hits = (i for i, text in enumerate(norm) if target in text)
    else:
        pattern = PATTERNS.get(field, DEFAULT)
        hits = (i for i, text in enumerate(lines) if pattern.search(text))
    # A numeral in an oxide's name is not a quantity. Keep the original band.
    i = max(hits, default=None, key=lambda j: (bool(nums(lines[j])), bool(CONTEXT.search(lines[j]))))
    if i is None:
        return
    return [i + 1, lines[i][:220], len(nums(lines[i]))]


def nums(text):
    return numbers(re.sub(r"(?i)\b[a-z]{1,2}[0-9₀-₉]*o[0-9₀-₉]+\b", "", text))


def recognize(page):
    scale = min(2.25, 1800 / max(page.rect.width, page.rect.height))
    import pymupdf
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
    out = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
                         input=pix.tobytes("png"), capture_output=True, check=True)
    return out.stdout.decode().splitlines()


def inspect_page(page, fields):
    words = page.get_text("words")
    lines = bands((x, (y+b)/2, b-y, t) for x, y, _, b, t, *_ in words)
    native = len(lines)
    if fields and len(words) < 15 and page.get_images():
        lines.extend(recognize(page))
    norm = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", line)).lower() for line in lines]
    markers = [(j+1, x[:140]) for j, x in enumerate(lines) if CONTEXT.search(x)]
    hits = {f: hit for f in sorted(fields) if (hit := find_line(f, lines, norm))}
    return dict(lines=digest(as_json(lines)), words=digest(as_json(words)),
                count=len(words), native=native, ocr_lines=len(lines)-native,
                context=markers[:2]+markers[-1:] if len(markers)>3 else markers,
                hits=hits)


def reread(store, h, targets, size):
    import pymupdf
    blob = store.read(h)
    if digest(blob) != h:
        raise ValueError("PDF digest changed")
    pages = {n+i for n in targets for i in (-1, 0, 1) if 1 <= n+i <= size}
    with pymupdf.open(stream=blob, filetype="pdf") as pdf:
        if len(pdf) != size:
            raise ValueError("page count changed", h, size, len(pdf))
        result = {str(n): inspect_page(pdf[n-1], targets.get(n, ())) for n in sorted(pages)}
    return dict(pages=result, direct=sorted(targets))


def run(root, routing):
    store = ContentStore(root/"cas")
    lengths = {d["sha256"]: d["pages"] for d in routing["documents"]}
    tasks = requests(ledger_rows(store, routing), lengths)
    docs = {h: reread(store, h, tasks[h], lengths[h]) for h in sorted(tasks)}
    return dict(documents=docs, ledger=routing["ledger"], candidate=routing["candidate"],
                pages=sum(len(x["pages"]) for x in docs.values()),
                direct=sum(len(x["direct"]) for x in docs.values()))


def cause(route, evidence, *, oxide=None, formula=None, gain=None, conflict=None):
    """Diagnose a baseline key. A search miss or a displayed null never proves G/H."""
    if gain:
        return "D" if gain["method"] == "recalculation" else "A"
    if (conflict and conflict["primary"] == "I") or (formula and formula["result"] == "incompatible inputs"):
        return "I"
    if oxide and oxide["cause"] in ("B", "C", "I"):
        return oxide["cause"]
    if route["gate"] == "access restricted" and evidence.get("blocked_refs"):
        return "F"
    if route["historical_gaps"] and not (formula and formula["formula"]):
        return "E"
    return "J"


def reading_summary(field, signals, documents):
    """Bind a hit to this field and this edition, not just to a nearby digit."""
    count, closest = 0, None
    sources = {}
    targets = defaultdict(set)
    whole = set()
    for sha, marks in signals:
        if isinstance(marks, int):
            whole.add(sha)
            targets[sha].update(documents[sha]["direct"])
        elif marks:
            targets[sha].update(m[0] if isinstance(m, list) else m for m in marks)
    for sha, found in targets.items():
        record = documents[sha]
        pages = sorted(found)
        sources[sha] = "all" if sha in whole else pages
        for n in pages:
            if n not in record["direct"]:
                raise ValueError("not a primary page", sha, n)
            result = record["pages"][str(n)]
            hit = result["hits"].get(field)
            if not hit:
                continue
            count += 1
            if not closest or hit[2] > closest["numbers"]:
                closest = dict(sha256=sha, page=n, band=hit[0], excerpt=hit[1],
                               numbers=hit[2], ocr=hit[0] > result["native"])
    return dict(checked=sources, matching_bands=count, best_cue=closest)


if __name__ == "__main__":
    from pathlib import Path
    import sys
    root, route, output = map(Path, sys.argv[1:])
    results = run(root, json.loads(gzip.decompress(route.read_bytes())))
    output.write_bytes(gzip.compress(as_json(results), mtime=0))
    print(len(results["documents"]), results["direct"], results["pages"])
