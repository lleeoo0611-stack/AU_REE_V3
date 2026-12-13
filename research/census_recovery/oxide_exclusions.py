"""Resolve competing measurements and isolate product assays by their true denominator."""

import re, collections
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.resource_measurements import printed_precision_positions, preferred_printed_reading
from au_ree_v3.census_binding_resources import eligible_oxide_edition
from au_ree_v3.resource_table_binding import candidate_numeric_spans, layout_line_spans, column_spans_overlap
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest, NUMBER
from au_ree_v3.comparability import TOTAL_REO_15
from oxide_distribution import one, single, spans
import inputs as z


def product_columns(pid, source, page, survey, qualified):
    h = source["sha256"]
    temporal = eligible_oxide_edition(source, qualified)
    clock = publication_bound(temporal, z.board["cutoff"])
    if not clock:
        return
    lines = survey.pages(h)[page - 1].splitlines()
    names = index_scope_aliases(z.registry[pid])
    for j, line in enumerate(lines):
        if not re.search(r"\bREO\s+wt% in MREC", line):
            continue
        name = single(
            v
            for k in range(max(0, j - 5), j)
            for v in spans(lines, page, k + 1)
            if any(a.casefold() in v.text.casefold() for a in names)
        )
        if not name:
            continue
        units = [t for t in spans(lines, page, j + 1) if t.text == "wt% in MREC"]
        unit = single(u for u in units if column_spans_overlap(u, name))
        if not unit:
            continue
        values = {}
        for n in range(j + 1, min(j + 32, len(lines))):
            row = candidate_numeric_spans(lines[n], page, n + 1)
            if len(row) != len(units):
                continue
            label = " ".join(lines[n][: row[0].start_column - 1].split())
            if not label and n > j + 1 and n + 1 < len(lines):
                label = " ".join(lines[n - 1 : n + 2 : 2])
            species = single(v for v in (*TOTAL_REO_15, "TREO") if re.search(r"\b" + v + r"\b", label))
            pos = single(v for v in row if column_spans_overlap(v, unit) and column_spans_overlap(v, name))
            if not species or not pos or not 0 < reported_interval(pos.text)[0] < 100:
                continue
            if species in values:
                break
            values[species] = dict(
                token=pos.text, locator=pos.locator, quote=lines[n].strip(), label=label.strip()
            )
            if species == "TREO":
                break
        if set(values) == set((*TOTAL_REO_15, "TREO")):
            yield dict(
                sha256=h,
                project_id=pid,
                page=page,
                url=source["url"],
                temporal=clock,
                material="MREC",
                heading=name.to_dict(),
                units=unit.to_dict(),
                measurements=values,
                receipt=source["receipt_sha256"],
            )


def products(scope, survey, qualified, data):
    groups = collections.defaultdict(list)
    for pid, docs in scope.items():
        for h, e in docs.items():
            for r in data["sources"][h]["occurrences"]:
                if "PRODUCT" not in r["mentions"]:
                    continue
                for t in product_columns(pid, e, r["page"], survey, qualified):
                    key = digest([pid, t["material"], {k: v["token"] for k, v in t["measurements"].items()}])
                    groups[key].append(t)
    for key, items in groups.items():
        yield dict(
            kind="PRODUCT_ONLY",
            sample_id=key,
            project_id=items[0]["project_id"],
            column_id="product",
            sample_count=1,
            material="MREC",
            unit="wt% in MREC",
            measurements={k: v["token"] for k, v in items[0]["measurements"].items()},
            note="相同專案與相同產品的十五種氧化物和 TREO 逐項相同，僅記一組樣本。產品分母不能代替礦石。",
            evidence=items,
        )


def conflict(source, survey, row):
    positions = []
    for hint in row["positions"]:
        h = source["sha256"]
        if hint["source_sha256"] != h:
            raise ValueError("Mismatched conflict source")
        page = hint["physical_page"]
        lines = survey.pages(h)[page - 1].splitlines()
        table = one(lines, page, r"^\s*" + re.escape(hint["table"]) + r"\s*:")
        first = table.line
        last = next(
            (i for i in range(first + 1, len(lines) + 1) if re.match(r"^\s*Table\s+\d+\s*:", lines[i - 1])),
            len(lines) + 1,
        )
        header = single(
            v
            for i in range(first, last)
            for v in spans(lines, page, i)
            if v.text.casefold() == hint["column"].casefold()
        )
        units = single(
            v
            for i in range(header.line + 1, header.line + 5)
            for v in spans(lines, page, i)
            if v.text == hint["raw_unit"] and column_spans_overlap(v, header)
        )
        n = single(i for i in range(units.line + 1, last) if " ".join(lines[i - 1].split()) == hint["quote"])
        val = single(
            v for v in spans(lines, page, n) if re.fullmatch(NUMBER, v.text) and column_spans_overlap(v, header)
        )
        if not val or val.text != hint["token"]:
            raise ValueError("Conflict input no longer present")
        positions.append(
            dict(
                physical_page=page,
                locator=val.locator,
                column=header.to_dict(),
                unit=units.to_dict(),
                raw_unit=units.text,
                token=val.text,
                position_kind="TABLE",
                title=table.to_dict(),
                quote=lines[n - 1].strip(),
                cutoff=lines[first].strip(),
                sha256=h,
                url=source["url"],
                receipt=source["receipt_sha256"],
            )
        )
    computed = printed_precision_positions(positions, row["comparison_unit"])
    preferred, flag = preferred_printed_reading(computed)
    return dict(
        preferred=preferred,
        flag=flag,
        unit=row["comparison_unit"],
        positions=computed,
        identity=row["identity"],
        policy=row["policy_sha256"],
        decision_id=source["temporal_decision"]["decision_id"],
    )


def conflicting_entries(scope, survey):
    out = {}
    for item in z.ev["sources"]["oxide/conflicts"]:
        for pair in item["conflict"]:
            pid = item["project_id"]
            src = scope[pid][pair["identity"]["source_sha256"]]
            r = conflict(src, survey, pair)
            if r["preferred"] is None:
                out[pid, item["column_id"]] = r
    return out


def elsewhere(pid, h, field, page, survey):
    lines = survey.pages(h)[page - 1].splitlines()
    aliases = index_scope_aliases(z.registry[pid])
    anchors = [(n, t.strip()) for n, t in enumerate(lines, 1) if re.match(r"^\s*Table \d+:", t)]
    if not anchors:
        return
    results = []
    for (start, title), stop in zip(anchors, [n for n, t in anchors[1:]] + [len(lines) + 1]):
        if "Mineral Resource" not in title:
            continue
        cols = [w for n in range(start + 1, min(stop, start + 5)) for w in spans(lines, page, n)]
        bound = [
            v
            for v in cols
            if re.search(r"\b" + re.escape(field[3:]) + r"\b", v.text, re.I) and not re.search("[+/-]", v.text)
        ]
        name = any(re.search(r"\b" + re.escape(k) + r"\b", title, re.I) for k in aliases)
        name = name or bool(
            registered_resource_scope(
                {
                    "caption_anchors": [
                        {"text": title, "physical_page": page, "locator": f"PDF page {page}, line {start}"}
                    ]
                },
                z.registry[pid],
            )
        )
        result = dict(title=title, line=start, project_match=name, separate_column=bool(bound))
        if bound:
            val = single(
                v
                for n in range(bound[0].line + 1, stop)
                if re.match(r"^\s*TOTAL\s+", lines[n - 1], re.I)
                for v in spans(lines, page, n)
                if column_spans_overlap(v, bound[0]) and re.fullmatch(NUMBER, v.text)
            )
            result.update(header=bound[0].to_dict(), total=val.to_dict() if val else None)
        results.append(result)
    return dict(sha256=h, page=page, boundaries=results)
