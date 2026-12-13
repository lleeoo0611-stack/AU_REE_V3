"""Separate project total headings whose TREO unit does not also identify the oxide units."""

import re
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.resource_table_binding import original_line_span, column_spans_overlap
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.source_inventory import verify_source_edition, CheckedSourceBody
from au_ree_v3.census_discovery import ZONE
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.sources import ContentStore
from au_ree_v3.observations import NUMBER
from au_ree_v3.comparability import TOTAL_REO_15
from oxide_distribution import single, one, spans
import inputs as z

out = z.W / "oxide"


def unlabelled(lines, pg, project):
    top = one(lines, pg, r"^\s*Annual Mineral Resources Statement\s*$")
    header = one(lines, pg, r"\bTonnes\s+% TREO\s+\w+\dO\d")
    total = one(lines, pg, r"^\s*Grand Total\s+")
    note = one(lines, pg, r"^\s*Appendix \d+.*JORC Resources for the")
    if not (top and header and total and note and top.line < header.line < total.line < note.line):
        return
    scope = one(lines, pg, r"^\s*[\w ]+ Project\s*$")
    if not scope or not top.line < scope.line < header.line:
        return
    if not registered_resource_scope({"caption_anchors": [scope.to_dict(), top.to_dict()]}, project):
        return
    if scope.text not in note.text or any(re.search(r"\b(?:ppm|ppb|kg/t)\b", s, re.I) for s in lines):
        return
    row = spans(lines, pg, total.line)
    result = {}
    for token in spans(lines, pg, header.line):
        if not re.fullmatch(r"[A-Z][a-z]?\d*O\d+", token.text):
            continue
        value = single(v for v in row if re.fullmatch(NUMBER, v.text) and column_spans_overlap(v, token))
        if value:
            result[token.text] = dict(
                header=token.to_dict(),
                reading=value.to_dict(),
                unit=None,
                chemistry="MATCH" if token.text in TOTAL_REO_15 else "NOT_THE_REQUESTED_OXIDE",
            )
    if result:
        return dict(
            page=pg,
            title=top.to_dict(),
            project=scope.to_dict(),
            unit_context=header.to_dict(),
            subtotal=total.to_dict(),
            version=note.to_dict(),
            fields=result,
            role="UNBOUND_DISPLAY_CANDIDATE_ONLY",
            reason="個別物種表頭未列單位，不能套用鄰欄 TREO 的百分比或推定為 ppm。保留不同氧化態，不自動換算。",
        )


def run():
    caps = z.read(out / "captures.json")
    cas = ContentStore(out / "cas")
    seen = set()
    results = []
    survey = CensusSourceSurvey(caps, cas.root, research_timezone=ZONE)
    for e in caps:
        h = e["sha256"]
        for pid in e["project_ids"]:
            if (h, pid) in seen:
                continue
            seen.add((h, pid))
            for pg, page in enumerate(survey.pages(h), 1):
                if not re.search(r"Grand Total", page, re.I):
                    continue
                row = unlabelled(page.splitlines(), pg, z.registry[pid])
                if not row:
                    continue
                temporal = verify_source_edition(
                    e, CheckedSourceBody(cas, h, cas.read(h)), z.board["cutoff"], ZONE
                )
                results.append(
                    dict(
                        row,
                        project_id=pid,
                        sha256=h,
                        url=e["url"],
                        temporal=temporal,
                        rule="UNLABELLED_COMPONENTS_V1",
                    )
                )
    z.save(out / "unlabelled.json", results)
    print([(r["project_id"], r["page"], len(r["fields"])) for r in results])


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
