"""Retry truncated report transfers with a larger bounded read; keep original failures intact."""

from oxide_intake import *
from au_ree_v3.source_inventory import verify_source_edition, CheckedSourceBody
from au_ree_v3.issuer_status import discover_named_project_witnesses
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.census_display_oxide_geometry import coordinate_oxide_facts
from au_ree_v3.census_display_recovery import native_resource_facts
from au_ree_v3.census_discovery import discovery_seed
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from oxide_recovery import record_page

C2 = ContentStore(S / "cas")


def supplement():
    previous = read(S / "appendices.json", [])
    done = {x["url"] for x in previous}
    plans = [
        x
        for x in routes.values()
        if x["status"] in ("RESPONSE_TOO_LARGE", "INCOMPLETE_RESPONSE") and x["url"] not in done
    ]
    for item, resp in zip(
        plans,
        public_responses(plans, "GET", 4, 28, 85 * 1024 * 1024, fetch_public, restricted_hosts=restricted),
        strict=True,
    ):
        row = dict(
            url=item["url"],
            status=resp.status,
            at=resp.at,
            http_status=resp.http_status,
            final=resp.final_url,
            mime=resp.response_mime,
            projects=item["projects"],
            earlier_status=item["status"],
        )
        if resp.status == "FETCHED":
            row.update(sha256=C2.put(resp.payload), size=len(resp.payload))
            if resp.payload.startswith(b"%PDF"):
                event, edition = capture_edition(
                    discovery_seed(item),
                    resp,
                    C2,
                    SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(cutoff)),
                    C2.prior_captures(),
                    collections.defaultdict(list),
                )
                row.update(edition=edition, status=event["status"])
        print(row["status"], row["url"][:80], row.get("size"), flush=True)
        previous.append(row)
        save("appendices", previous)
    catalog = [x["edition"] for x in previous if x.get("edition")]
    survey = CensusSourceSurvey(catalog, C2.root, research_timezone=ZONE)
    for item in previous:
        if not item.get("edition"):
            continue
        e = item["edition"]
        h = e["sha256"]
        validity = verify_source_edition(e, CheckedSourceBody(C2, h, C2.read(h)), cutoff, ZONE)
        pages = survey.pages(h)
        candidates = [q for pg, t in enumerate(pages, 1) if (q := record_page(t, pg))]
        matched = {}
        for pid in item["projects"]:
            doc = survey.document(h)
            if not doc:
                continue
            w = next(discover_named_project_witnesses(doc, e["source_key"], reg[pid]), None)
            if not w or validity["status"] != "ELIGIBLE":
                continue
            temporal = TemporalDecision(**e["temporal_decision"])
            facts = list(native_resource_facts(reg[pid], e, survey, temporal)) + list(
                coordinate_oxide_facts(reg[pid], e, survey, temporal, {"el_" + t.lower() for t in TOTAL_REO_15})
            )
            matched[pid] = dict(
                witness=w,
                oxide=[v for v in facts if v[0].startswith("el_") or v[0] in ("ndpr", "magnet_reo", "hree_dytb")],
            )
        item.update(verification=validity, pages=len(pages), species=candidates, matched=matched)
        print(h, len(pages), len(candidates), list(matched), flush=True)
        save("appendices", previous)


if __name__ == "__main__":
    with using_pdf_parse_cache(W / "views"):
        supplement()
