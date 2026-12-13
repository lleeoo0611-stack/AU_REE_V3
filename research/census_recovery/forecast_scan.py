"""Survey rate and production milestone passages once per original, retaining exact witnesses."""

from collections import defaultdict
import re
from zoneinfo import ZoneInfo
import inputs as z
from au_ree_v3.sources import validate_capture_proof
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.contracts.temporal import TemporalDecision, evaluate_temporal

AREA = z.W / "forecast"
PRODUCT, RATE, START = "product", "forecast_annual_output", "planned_start"
FIELDS = (PRODUCT, RATE, START)
ACTIVE = re.compile(
    r"\b(?:start(?:ing)?|first|commenc\w+|produc\w+|commission\w+|on[ -]?stream|operat\w+|ramp.up|sales)\b", re.I
)
TIME = re.compile(r"\b(?:(?:H[12]|Q[1234]|FY|CY|[1-4][QH])[- ]?)?20[0-5]\d\b", re.I)
ANNUAL = re.compile(
    r"(?<![a-z])(?:[mk]?[wd]?t\s*(?:p\.?\s*a\.?|/\s*(?:yr|y|annum|a))\b|tonnes? (?:a year|per year|per annum)\b)|\b(?:annual(?:ised|ly)?|steady.state|life.of.mine average)\b.{0,42}\b(?:output|production|sales)",
    re.I,
)
MATERIAL = re.compile(
    r"\b(?:M[HR]E[OC]|HMC|REMC|MREC|MREO|REC|NdPr|TREO|Dy2O3|Tb4O7|rare earth (?:oxide|carbonate|concentrate|phosphate)|mineral concentrate|monazite concentrate|ferroniobium|xenotime concentrate|heavy mineral concentrate|mixed carbonate)\b",
    re.I,
)
OUTPUT = re.compile(
    r"\b(?:produc\w*|generat\w*|sell|sold|commercial|saleable|marketable|offtake|export\w*|output|manufactur\w*|recover\w*|supply|deliver\w*|DFS|BFS|PFS|[Ss]coping [Ss]tudy)\b",
    re.I,
)


def sources(g):
    docs = defaultdict(dict)
    for ed in z.editions:
        h = ed["sha256"]
        td = ed["temporal_decision"]
        if not td.get("source_sha256"):
            witness = validate_capture_proof(z.store, ed["receipt_sha256"], h, ZoneInfo("Asia/Taipei"))
            td = evaluate_temporal(
                source_sha256=h,
                cutoff=z.board["cutoff"],
                observation_role="DOCUMENT",
                acquired_at=ed["acquired_at"],
                evidence=(witness,),
            ).to_dict()
            ed = dict(ed, temporal_decision=td)
        if td["source_sha256"] != h or not publication_bound(TemporalDecision(**td), z.board["cutoff"]):
            continue
        for pid in set(g) & set(ed["project_ids"]):
            if h not in docs[pid] or td["publication_date"]:
                docs[pid][h] = ed
    for pid in g:
        for field in (*FIELDS, "latest_study"):
            for item in z.pr[pid]["cells"][field]["entries"]:
                e = item["evidence"]
                h = e["sha256"]
                if h and z.store.path(h).exists():
                    docs[pid].setdefault(
                        h,
                        dict(
                            sha256=h,
                            kind="pdf",
                            url=e["url"],
                            final_url=e["url"],
                            project_ids=[pid],
                            receipt_sha256=e.get("metadata", {}).get("intake_sha256"),
                            prior_anchor=e,
                        ),
                    )
    return docs


def groups():
    targets = defaultdict(list)
    for pid, f in z.keys("forecast"):
        targets[pid].append(f)
    return dict(sorted(targets.items(), key=lambda x: (len(x[1]), x[0])))


def panels(body):
    """Find dates, units, explicit products. No date or output assigned merely by proximity."""
    lines = [" ".join(t.split()) for t in body.splitlines()]
    for i, line in enumerate(lines):
        if not line:
            continue
        span = " ".join(x for x in lines[i : i + 4] if x)
        kinds = []
        if (ACTIVE.search(line) or TIME.search(line)) and ACTIVE.search(span) and TIME.search(span):
            kinds.append(START)
        if ANNUAL.search(line) or (line.endswith(("per", "/")) and ANNUAL.search(span)):
            kinds.append(RATE)
        if MATERIAL.search(line) and OUTPUT.search(" ".join(lines[max(0, i - 3) : i + 4])):
            kinds.append(PRODUCT)
        if kinds:
            yield {"line": i + 1, "hints": kinds, "text": line, "after": span}
