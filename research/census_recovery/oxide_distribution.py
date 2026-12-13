"""Tie an issuer MRE composition graph to the preceding declared cut-off, never the price column."""

import re
from decimal import Decimal
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.census_display_standard import entry
from au_ree_v3.normalization import reported_interval
from au_ree_v3.observations import digest, NUMBER
from au_ree_v3.resource_table_binding import layout_line_spans, original_line_span, column_spans_overlap
from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_binding_resources import OXIDE_GROUPS, eligible_oxide_edition
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.issuer_status import index_scope_aliases

_header = re.compile(r"^MRE TREO value and distribution$", re.I | re.M)
_ref = re.compile(r'ASX announcement (\d+ \w+ \d{4}), [“"]([^”"]*Mineral Resource Estimate)[”"]', re.I)


def single(items):
    values = list(items)
    return values[0] if len(values) == 1 else None


def one(lines, page, rx):
    return single(
        original_line_span(lines, n, page) for n, line in enumerate(lines, 1) if re.search(rx, line, re.I)
    )


def spans(lines, p, k):
    return layout_line_spans(lines[k - 1], p, k, disjoint=True)


def anchor(s):
    return s.to_dict()


def amt(s):
    return reported_interval(s.text.rstrip("%"))


def extract_rows(lines, page):
    label = one(lines, page, r"^\s*Value\s+Distribution\s*$")
    if not label:
        return {}
    left, right = spans(lines, page, label.line)
    values = {}
    for k in range(label.line + 1, len(lines) + 1):
        row = spans(lines, page, k)
        for a, b, c in zip(row, row[1:], row[2:]):
            if not (
                b.text in TOTAL_REO_15
                and column_spans_overlap(a, left)
                and re.fullmatch(NUMBER + "%", a.text)
                and re.fullmatch(NUMBER + "%", c.text)
                and left.end_column < b.start_column < c.start_column
            ):
                continue
            if b.text in values:
                return {}
            values[b.text] = (a, b, c)
    if set(values) != set(TOTAL_REO_15):
        return {}
    if any(len({x[i].start_column for x in values.values()}) != 1 for i in (1, 2)):
        return {}
    percentages = [amt(v[2]) for v in values.values()]
    if not all(0 < x <= 100 for x, y, z in percentages) or not sum(y for x, y, z in percentages) <= 100 <= sum(
        z for x, y, z in percentages
    ):
        return {}
    return values


def table_binding(doc, p, project):
    lines = doc.pages[p - 3].splitlines()
    link = doc.pages[p - 2].splitlines()
    title = one(lines, p - 2, r"^\s*[^.]{2,75} Mineral Resource estimate\s*$")
    if not title or not registered_resource_scope({"caption_anchors": [anchor(title)]}, project):
        return
    if not any(line.strip() == title.text for line in link):
        return
    number = one(lines, p - 2, r"At\s+" + NUMBER + r"\s+ppm cut.?off grade")
    total = one(lines, p - 2, r"\bTotal\s+Inferred\s+\d+")
    header = one(lines, p - 2, r"\bTonnes\s+TREO\s+")
    ref = one(lines, p - 2, _ref.pattern)
    if not all((total, header, ref, number)) or not _ref.search(ref.text):
        return
    if not any(
        _ref.search(line) and _ref.search(line).groups() == _ref.search(ref.text).groups() for line in link
    ):
        return
    cut = re.search(NUMBER, number.text)[0]
    heads = spans(lines, p - 2, header.line)
    units = spans(lines, p - 2, header.line + 2)
    row = spans(lines, p - 2, total.line)
    blocks = {}
    for key in ("Tonnes", "TREO", *OXIDE_GROUPS["magnet_reo"]):
        head = single(v for v in heads if v.text == key)
        if not head:
            return
        unit = single(
            v
            for v in units
            if v.text == ("(Mt)" if key == "Tonnes" else "(ppm)") and column_spans_overlap(v, head)
        )
        val = single(v for v in row if re.fullmatch(NUMBER, v.text) and column_spans_overlap(v, head))
        if not unit or not val:
            return
        blocks[key] = dict(value=val.text, header=anchor(head), position=anchor(val), unit=anchor(unit))
    combined = r"\s+".join(re.escape(s) for s in (cut, blocks["Tonnes"]["value"], blocks["TREO"]["value"]))
    confirmation = one(link, p - 1, combined)
    analyte = one(link, p - 1, r"^\s*\(ppm TREO\)\s*$")
    if not confirmation or not analyte:
        return
    return dict(
        scope=title.text,
        heading=anchor(title),
        cutoff=dict(amount=cut, unit="ppm", analyte="TREO"),
        threshold=anchor(number),
        unit=anchor(analyte),
        class_row=anchor(total),
        cross_check=anchor(confirmation),
        cited_announcement=anchor(ref),
        reference_day_text=_ref.search(ref.text)[1],
        components=blocks,
    )


def tie_charts(lines, page, data, cells):
    grade = data["components"]["TREO"]["value"]
    if not one(lines, page, r"\b" + re.escape(grade) + r"\s*ppm\b"):
        return
    controls = {}
    for code in OXIDE_GROUPS["magnet_reo"]:
        g, lo, hi = reported_interval(grade)
        n, low, high = reported_interval(data["components"][code]["value"])
        v, a, b = amt(cells[code][2])
        if max(low * 100 / hi, a) > min(high * 100 / lo, b):
            return
        controls[code] = dict(
            printed_pct=str(v), interval=[str(a), str(b)], from_ore=[str(low * 100 / hi), str(high * 100 / lo)]
        )
    return controls


def chart_facts(project, edition, survey, qualified, cutoff):
    td = eligible_oxide_edition(edition, qualified)
    clock = publication_bound(td, cutoff) if td else None
    if not clock:
        return
    doc = survey.document(edition["sha256"])
    if not doc:
        return
    for page, text in enumerate(doc.pages, 1):
        if page < 3 or "TREO % distribution" not in text or "MRE TREO value and distribution" not in text:
            continue
        lines = text.splitlines()
        context = table_binding(doc, page, project)
        cells = extract_rows(lines, page)
        if not context or not cells:
            continue
        control = tie_charts(lines, page, context, cells)
        chemical = one(lines, page, r"^\s*TREO \(Total Rare Earth Oxide\)\s*=")
        header = one(lines, page, r"TREO % distribution")
        if (
            not control
            or not chemical
            or set(chemical.text.split("=")[-1].strip().split(" + ")) != set(TOTAL_REO_15)
        ):
            continue
        statement = digest([edition["sha256"], page, context["class_row"], context["reference_day_text"]])
        for code, (price, label, value) in cells.items():
            v, lo, hi = amt(value)
            metadata = dict(
                rule="issuer-mre-treo-distribution-v1",
                material="REPORTED_TREO",
                unit_label="% of TREO",
                cutoff=context["cutoff"],
                cross_page=context,
                controls=control,
                category_header=anchor(header),
                definition=anchor(chemical),
                ignored_price=anchor(price),
                species_label=anchor(label),
                cell=anchor(value),
                date_role="CITED_MRE_RELEASE_ONLY",
                temporal_decision_id=td.decision_id,
            )
            proof = source_anchor(
                edition, page=page, quote=lines[value.line - 1].strip(), locator=value.locator, **metadata
            )
            scope = (
                context["scope"]
                + " · "
                + context["reference_day_text"]
                + " ASX · "
                + context["components"]["Tonnes"]["value"]
                + " Mt · "
                + context["components"]["TREO"]["value"]
                + " ppm TREO"
            )
            rec = entry(
                str(v),
                "AS_REPORTED_RESOURCE",
                {**proof, **clock},
                raw_value=str(v),
                raw_unit="%",
                unit="% of TREO",
                basis=code,
                material="REPORTED_TREO",
                category="INFERRED_ONLY",
                scope=scope,
                statement_id=statement,
                statement_date="",
                native_precision=[str(lo), str(hi)],
            )
            yield "el_" + code.lower(), rec
