"""Look for image-only oxide measurements. A text hit alone never supplies a grade."""

from oxide_recovery import *
from au_ree_v3.census_binding_resources import BlankPageOCR
from au_ree_v3.census_rule_trial_run import MODEL
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.issuer_status import index_scope_aliases
from hashlib import sha256
from pathlib import Path


def run():
    start = time.monotonic()
    data = z.read(out / "reread.json.gz")
    catalog = z.read(out / "catalogue.json")
    unbound = {r["sha256"]: r for r in catalog["catalogue_checks"] if r["status"] != "registered"}
    pending = {h: e for h, e in unbound.items() if h not in data["sources"]}
    extra = CensusSourceSurvey([{"sha256": h, "kind": "pdf"} for h in pending], out / "cas")
    other = {}
    for h, e in pending.items():
        text = extra.pages(h)
        identity = {}
        for pid in e["requested"]:
            aliases = index_scope_aliases(z.registry[pid])
            identity[pid] = [
                pg
                for pg, t in enumerate(text, 1)
                if any(re.search(r"\b" + re.escape(k) + r"\b", t, re.I) for k in aliases)
            ]
        other[h] = dict(
            pages=len(text),
            names=identity,
            oxide_positions=[item for pg, t in enumerate(text, 1) if (item := record_page(t, pg))],
        )
    z.save(out / "unbound.json.gz", other)
    print("Other SHA/pages", len(other), sum(v["pages"] for v in other.values()), flush=True)
    reader = BlankPageOCR(z.survey, MODEL, None)
    keys = set()
    for h, r in data["sources"].items():
        for page in r["empty_pages"]:
            keys.add((h, page))
        for page, t in enumerate(z.survey.pages(h), 1):
            if (
                re.search(
                    "(?i)JORC Resources All Attributes|REO distribution|distribution (of|in) (the )?(rare earth oxide|TREO)|TREO distribution|REO basket composition|TREO composition",
                    t,
                )
                and len(set(species.findall(t))) < 3
            ):
                keys.add((h, page))
    print("OCR", len(keys), flush=True)
    views = out / "ocr"
    views.mkdir(exist_ok=True)
    for h, page in sorted(keys):
        path = views / f"{h}-{page}.json"
        if not path.is_file():
            t = reader.read(h, page)
            detail = reader.records[h, page].copy()
            detail.pop("text", None)
            z.save(
                path,
                dict(
                    sha256=h,
                    page=page,
                    record=detail,
                    appearance=record_page(t, page),
                    model=sha256(MODEL.read_bytes()).hexdigest(),
                ),
            )
    items = [z.read(views / f"{h}-{n}.json") for h, n in sorted(keys)]
    print(
        [
            (x["sha256"][:6], x["page"], x["record"]["status"], len(x["appearance"].get("species", [])))
            for x in items
        ],
        flush=True,
    )
    z.save(
        out / "image.json.gz",
        dict(
            items=items,
            seconds=time.monotonic() - start,
            peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
