"""Reopen an indexed reclassification as a complete, separate edition, including paired oxide tables."""

from decimal import Decimal
from datetime import datetime
from zoneinfo import ZoneInfo
import re
from collections import defaultdict, Counter
from au_ree_v3.census_resource_quantity_lanes import read_line_spans
from au_ree_v3.issuer_publication import parse_index
from au_ree_v3.normalization import reported_interval
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.observations import digest
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.researcher_resource_rules import publication_bound
import inputs as z


def compact(t):
    return " ".join(t.split())


def check_quote(doc, e):
    if compact(e["quote"]) not in compact(doc.pages[e["page"] - 1]):
        raise ValueError(e["locator"])


def version(s, prior):
    pub = s["publication"]
    source = s["source"]
    h = source["sha256"]
    doc = z.survey.document(h)
    z.store.read(h)
    proof = publication_bound(TemporalDecision(**source["temporal_decision"]), z.board["cutoff"])
    idx = parse_index(z.store.read(pub["index_sha256"]), pub["ticker"])
    (row,) = [t for t in idx["items"] if source["url"].endswith("/" + t["documentKey"])]
    day = datetime.fromisoformat(row["date"]).astimezone(ZoneInfo("Asia/Taipei")).date().isoformat()
    if row != pub["item"] or day != pub["day_taipei"] or not proof:
        raise ValueError("date")
    for e in [pub["release"], pub["previous_resource"], s["scope"], s["project_link"], *s["captions"]]:
        check_quote(doc, e)
    if not re.search(r"unchanged", pub["previous_resource"]["quote"], re.I):
        raise ValueError("change")
    (total,) = [t for t in s["reported_rows"] if t["classification"] == "Total"]
    result = {}
    for tag, f, unit, k in (
        ("inf_ore_mt", "ore_t", "Mt", 1000000),
        ("inf_treo_kt", "contained_treo_t", "kt", 1000),
        ("inf_treo_grade", "treo_grade_ppm", "ppm", 1),
    ):
        (old,) = prior[tag]["entries"]
        current = reported_interval(total[f])[0] / k
        oldsource = old["evidence"]["sha256"]
        z.store.read(oldsource)
        if old["unit"] != unit or Decimal(old["value"]) != current or oldsource == h:
            raise ValueError(tag)
        result[f] = dict(original=oldsource, old_inferred=old["value"], new_total=current, unit=unit)
    return doc, dict(previous=pub["previous_resource"], comparison=result, publication_day=day, decision=proof)


def verify_rows(rows, doc):
    for t in rows:
        for name in ("table_1", "table_2"):
            q = t[name]
            if compact(doc.locate(q["page"], line=q["line"]).text) != q["quote"]:
                raise ValueError(q)
        for field in t["physical_values"].values():
            a = field["cell"]
            literal = field["literal"]
            line = doc.locate(a["physical_page"], line=a["line"]).text
            if line[a["start_column"] - 1 : a["end_column"]] != literal:
                raise ValueError(a)


def panels(doc, expected):
    for page, t in enumerate(doc.pages, 1):
        ls = t.splitlines()
        for n, header in enumerate(ls):
            species = list(re.finditer(r"\b[A-Z][a-z]?\d*O\d+\b", header))
            if len(species) != 15 or len({m[0] for m in species}) != 15:
                continue
            caption = compact(" ".join(ls[max(0, n - 4) : n]))
            if not re.search("Indicated/Inferred Mineral Resource Estimate", caption, re.I):
                continue
            units = read_line_spans(doc, page, n + 2)
            if len(units) != len(species) or len({v.text for v in units}) != 1:
                continue
            for pos in range(n + 2, len(ls)):
                if not ls[pos].strip() or re.match(r"^\s*(Indicated|Inferred)\s*$", ls[pos]):
                    continue
                values = read_line_spans(doc, page, pos + 1)
                label = values[0].text
                cat = "Total" if label == "Total" else ls[pos + 1].strip()
                key = ("Global" if label == "Total" else label, cat)
                if key not in expected or len(values) != len(species) + 1:
                    break
                for m, u, v in zip(species, units, values[1:], strict=True):
                    yield (
                        key,
                        m[0],
                        u.text,
                        dict(
                            heading=m[0],
                            header_locator=f"PDF page {page}, line {n + 1}, columns {m.start() + 1}-{m.end()}",
                            unit=u.to_dict(),
                            cell=v.to_dict(),
                            caption=caption,
                        ),
                    )
                if label == "Total":
                    break


def paired_oxides(doc, rows):
    raw = defaultdict(dict)
    by = {(r["block"], r["classification"]): r for r in rows}
    for key, sp, u, c in panels(doc, by):
        if u in raw[key, sp]:
            raise ValueError("duplicate unit")
        raw[key, sp][u] = c
    if len(raw) != 15 * len(rows):
        raise ValueError("panel coverage")
    for ((b, k), sp), obs in raw.items():
        mass = reported_interval(by[b, k]["ore_t"])
        ppm = reported_interval(obs["ppm"]["cell"]["text"])
        t = reported_interval(obs["t"]["cell"]["text"])
        expected = [mass[i] * ppm[i] / 1000000 for i in (1, 2)]
        yield dict(
            block=b,
            classification=k,
            species=sp,
            reported_ppm=ppm[0],
            reported_t=t[0],
            evidence=obs,
            expected_t=expected,
            reported_t_bounds=t[1:],
            intersects=max(expected[0], t[1]) <= min(expected[1], t[2]),
        )


def rollup(rows):
    for category in sorted({r["classification"] for r in rows} - {"Total"}):
        parts = [r for r in rows if r["classification"] == category]

        def amounts(field):
            return [reported_interval(r[field]) for r in parts]

        masses = amounts("ore_t")
        grades = amounts("treo_grade_ppm")
        q = amounts("contained_treo_t")
        mass = [sum(v) for v in zip(*masses)]
        tons = [sum(v) for v in zip(*q)]
        weighted = [
            sum(a[i] * g[i] for a, g in zip(masses, grades)) / mass[j] for i, j in [(0, 0), (1, 2), (2, 1)]
        ]
        yield dict(
            category=category,
            ore_t=mass,
            grade_ppm=weighted,
            contained_t=tons,
            ids=[digest(r) for r in parts],
            formula="sum(t), sum(t*ppm)/sum(t), sum(reported contained t)",
            precision="point, lower, upper",
        )


def run():
    s = z.ev["new_statement"]
    p = z.pr[s["project_id"]]
    rows = s["reported_rows"]
    doc, edition = version(s, p["cells"])
    verify_rows(rows, doc)
    ox = list(paired_oxides(doc, rows))
    comparisons = list(rollup(rows))
    check_quote(doc, s["indicated_reconciliation"]["page_1"])
    changed = [k for k, c in p["cells"].items() if k.startswith("mi_") and c["status"] == "NOT_APPLICABLE"]
    print(len(ox), Counter(t["intersects"] for t in ox), changed)
    z.save(
        z.W / "restore/revision.json",
        dict(
            s,
            edition=edition,
            oxides=ox,
            calculations=comparisons,
            role="SEPARATE_EDITION",
            old_na_affected=changed,
            conflicts=[(x["block"], x["classification"], x["species"]) for x in ox if not x["intersects"]],
        ),
    )


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
