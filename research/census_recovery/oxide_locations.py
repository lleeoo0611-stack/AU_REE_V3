"""Run the existing resource table reader on source pages with chemical-position leads."""

from oxide_recovery import *
from au_ree_v3.census_balance import species_index
from au_ree_v3.resource_column_map import resource_tables
from au_ree_v3.census_species_match import match_species, inspect_line
from au_ree_v3.resource_statement_text import registered_resource_scope
from au_ree_v3.resource_table_binding import original_line_span
import pymupdf


def run():
    start = time.monotonic()
    scopes, q, s = inputs()
    reviewed = z.read(out / "reread.json.gz")
    historical = z.read(z.D / "final-a/census_field_binding_loop.json.gz")
    tables = historical["table_inventory"]
    ocr = {h: [t for t in v if t.get("method") == "ocr"] for h, v in tables.items()}
    hist = {}
    old = {(row["project_id"], row["column_id"]): row["evidence"] for row in historical["terminal_ledger"]}
    for row in historical["attempts"]:
        k = row["project_id"], row["column_id"]
        if k not in z.miss or k[1] not in requested.get(k[0], ()):
            continue
        held = old[k].get("alternatives") or []
        located = row["had_located_candidate"]
        hist.setdefault(k[0], {})[k[1]] = dict(
            had_located_candidate=located,
            prior_position="NO_LOCATION"
            if not located
            else "NUMBER"
            if any(x.get("candidate_value") for x in held)
            else "EMPTY",
            numeric=[x for x in held if x.get("candidate_value")],
        )
    del historical, tables
    docs = {h: [{"sha256": h}] for h in reviewed["sources"]}
    data = {}
    seen = 0
    cells = 0
    records = {}
    for h, source in docs.items():
        path = out / "extract" / ("locations-" + h + ".json")
        if not path.is_file():
            leads = species_index(dict(documents=source), s)
            pages = {n for f, values in leads.items() for _, n, _ in values}
            earlier = {v for n in pages for v in (n - 1, n, n + 1) if 1 <= v <= len(s.pages(h))}
            positions = []
            if earlier:
                with pymupdf.open(stream=s.cas.read(h), filetype="pdf") as pdf:
                    positions = list(
                        resource_tables(
                            h, ((i, [v[:5] for v in pdf[i - 1].get_text("words")]) for i in sorted(earlier))
                        )
                    )
            z.save(path, dict(positions=positions, leads=leads, read_pages=sorted(earlier)))
        data[h] = z.read(path)
        seen += len(data[h]["read_pages"])
        cells += sum(len(t["cells"]) for t in data[h]["positions"])
    inventory = {h: r["positions"] + ocr.get(h, []) for h, r in data.items()}
    for pid, projects in requested.items():
        fields_here = fields & projects
        review = dict(species_pages=collections.defaultdict(list))
        scope = {h: scopes[pid][h] for h in reviewed["scope"][pid]}
        for h in scope:
            for f, hits in data[h]["leads"].items():
                review["species_pages"][f].extend(hits)
        candidates = list(match_species(z.pr[pid], fields_here, review, inventory, scope, s, q, cutoff))
        review["direct"] = candidates
        review["history"] = hist.get(pid)
        for f in fields_here:
            r = review["species_review"].setdefault(f, {"pages": [], "outcomes": {}})
            anchor = z.pr[pid]["cells"]["mre_scope"]["entries"][0]["evidence"]
            for h, pg, line in review["species_pages"][f]:
                if h == anchor.get("sha256") and pg == anchor.get("page"):
                    locs = list(inspect_line(f, s.pages(h)[pg - 1]))
                    r["pages"].append(dict(sha256=h, page=pg, result="selected_page", positions=locs))
        records[pid] = review
        if candidates:
            print(pid, len(candidates), flush=True)
    z.save(
        out / "locations.json.gz",
        dict(
            reviews=records,
            pages=seen,
            cells=cells,
            ocr_tables=sum(len(ocr.get(k, [])) for k in data),
            tables=sum(len(t) for t in inventory.values()),
            seconds=time.monotonic() - start,
            peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )
    print(seen, cells)


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
