"""Order public document requests by missing operands. Never select research values here."""

import re
from collections import defaultdict, Counter
from urllib.parse import unquote, urlsplit

if __package__:
    from . import public_intake as api
else:
    import public_intake as api


def targets(projects, missing, calculations):
    """One request per upstream operand even when two calculations depend on it."""
    links = defaultdict(set)
    for row in calculations:
        operands = row["audit"].get("missing", [])
        if not row["projected"] and len(operands) == 1:
            links[row["project_id"], operands[0]].add(row["column_id"])
    groups = {}
    for pid, project in projects.items():
        cells = project["cells"]
        gaps = {key for key in cells if (pid, key) in missing}
        oxides = {k for k in cells if k.startswith("el_")}
        grades = {"inf_treo_grade", "mi_treo_grade"}
        scope = "mre_scope" in gaps
        whole = bool(cells["mre_scope"]["entries"]) and not grades & gaps and oxides <= gaps
        inputs = {k: sorted(v) for (i, k), v in links.items() if i == pid and k in gaps}
        if whole or inputs or scope:
            groups[pid] = dict(oxide_panel=whole, operands=inputs, resource_window=scope,
                               window_signal=bool(project.get("mre_window_review", {}).get("resource_mentions")),
                               affected=sorted(gaps & (oxides | grades | {"ndpr", "magnet_reo", "hree_dytb",
                                   "mi_treo_kt", "inf_treo_kt", "mre_scope", "mre_date", "mre_cutoff"})))
    return groups


def directory_links(route, data, projects):
    """Follow DSpace ORIGINAL bitstreams only after exact government tenure matching."""
    role = route["role"]
    if role == "discovery":
        objects = data.get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", [])
        for record in objects:
            doc = record.get("_embedded", {}).get("indexableObject", {})
            clean = lambda s: re.sub(r"\s+", "", s).upper()
            tenures = {clean(x["value"]) for x in doc.get("metadata", {}).get("dc.identifier.tenure", [])}
            bound = [i for i in route["projects"] if tenures.intersection(
                clean(k) for k in api.values(projects, i, "tenements"))]
            if bound and "bundles" in doc.get("_links", {}):
                yield doc["_links"]["bundles"]["href"], "bundles", bound, doc["name"]
    if role == "bundles":
        for bundle in data.get("_embedded", {}).get("bundles", []):
            if bundle["name"] == "ORIGINAL":
                yield bundle["_links"]["bitstreams"]["href"], "streams", route["projects"], route["title"]
    if role == "streams":
        for item in data.get("_embedded", {}).get("bitstreams", []):
            if item["name"].lower().endswith(".pdf") and "content" in item["_links"]:
                yield item["_links"]["content"]["href"], "pdf", route["projects"], route["title"]


def expand(queue, routes, cas, projects, prior):
    import json

    seen = prior.keys() | routes.keys()
    for row in routes.values():
        if row["role"] not in {"discovery", "bundles", "streams"} or row["status"] != "FETCHED":
            continue
        try:
            data = json.loads(cas.read(row["sha256"]))
        except (ValueError, UnicodeError):
            continue
        if not isinstance(data, dict):
            continue
        for url, role, ids, title in directory_links(row, data, projects):
            if urlsplit(url).hostname == urlsplit(row["final"]).hostname:
                api.add(projects, queue, seen, url, ids, role, title=title, parent_sha=row["sha256"])


TOPIC = re.compile(r"\b(?:REE|MRE|JORC|DFS|PFS|TREO|HREE|REO|monazite|xenotime|terbium)\b|"
                   r"resource|rare.earth|oxide|metallurg|feasibility|scoping|annual.report|distribution", re.I)
EXCLUDE = re.compile(r"retract|prospectus|director|notice.of|capital|governance|appendix.3|"
                     r"remuneration|shareholder|dividend|water.management|annual.general|proxy", re.I)


def public_files(row, body):
    import json
    from au_ree_v3.issuer_publication import parse_index, file_url

    if row["role"] == "index":
        for item in parse_index(body, row["code"])["items"]:
            if item.get("documentKey"):
                yield file_url(item["documentKey"]), item["headline"], item["date"]
    if row["role"] == "media":
        items = json.loads(body)
        for obj in items if isinstance(items, list) else ():
            if isinstance(obj, dict) and obj.get("mime_type") == "application/pdf" and obj.get("source_url"):
                # A CMS upload timestamp is not evidence of publication.
                yield obj["source_url"], obj.get("title", {}).get("rendered", ""), ""


def prioritize(groups, pending, prior):
    """Laplace-smoothed capture yield per host, weighted by demand per estimated MiB."""
    successes, requests, volume = Counter(), Counter(), Counter()
    for row in prior.values():
        if row["role"] != "pdf":
            continue
        host = urlsplit(row["url"]).hostname
        requests[host] += 1
        if row.get("receipt"):
            successes[host] += 1
            volume[host] += row.get("size", 0)

    def score(row):
        host = urlsplit(row["url"]).hostname
        demand = sum(len(groups[i]["affected"]) + sum(map(len, groups[i]["operands"].values()))
                     for i in row["projects"] if i in groups)
        avg = volume[host] / (max(1, successes[host]) * 1048576)
        row.update(demand=demand, previous_successes=successes[host], previous_attempts=requests[host])
        row["priority"] = round(demand * (1 + successes[host]) / (2 + requests[host]) / max(1, avg), 6)
        return -row["priority"], row["url"]

    return sorted(pending.values(), key=score)


def leads(routes, prior, cas, projects, groups, restricted, editions):
    from descriptive_evidence import names
    seen = routes.keys() | prior.keys() | {e["url"] for e in editions}
    subset = {k: projects[k] for k in groups}
    pending = {}
    for row in routes.values():
        if row.get("status") != "FETCHED" or row["role"] not in {"index", "media"}:
            continue
        try:
            files = list(public_files(row, cas.read(row["sha256"])))
        except (ValueError, KeyError, TypeError):
            continue
        for url, title, day in files:
            label = unquote(title + " " + urlsplit(url).path).replace("_", " ")
            if EXCLUDE.search(label) or urlsplit(url).hostname in restricted:
                continue
            named = [i for i in row["projects"] if i in subset and names(i).search(label)]
            if named or TOPIC.search(label):
                api.add(subset, pending, seen, url, named or row["projects"], "pdf",
                        row["code"], title, day, row["sha256"])
    pages = [r for r in (prior | routes).values() if r.get("sha256") and cas.path(r["sha256"]).is_file()
             and groups.keys() & set(r.get("projects", []))]
    for row in api.schedule_links(subset, pages, cas, seen, restricted):
        if row["role"] == "pdf" and TOPIC.search(row["title"] + unquote(row["url"].split("/")[-1])):
            api.add(subset, pending, seen, row["url"], row["projects"], "pdf", row["code"],
                    row["title"], row["instant"], row["parents"][0])
    return prioritize(groups, pending, prior)


def activate(path, parent, view, store, rules):
    import json
    from hashlib import sha256
    from pathlib import Path

    pin = api.read(path)
    if pin["parent"] != parent["candidate_id"] or pin["cutoff"] != parent["cutoff"]:
        raise ValueError("target plan belongs to another study")
    for key in pin["sources"].values():
        store.read(key)
    for h in pin["responses"]:
        store.read(h)
    if not hasattr(view, "reconstruction"):
        raise ValueError("targeted capture requires reconstruction")
    view.details = {}
    directory = Path(__file__).parent
    rules["sections"] = sha256(json.dumps([rules["context"], rules["window"], *[
        sha256((directory / name).read_bytes()).hexdigest()
        for name in ("window_disclosures.py", "materialize.py")
    ]]).encode()).hexdigest()


def seal(args, root, parent, projects, store, work):
    """Online once. Subsequent runs read the CAS and supplement pointers without sockets."""
    import json, gzip
    from archive_projection import PARENT

    args.reconstruct = True
    if args.advance or args.update or args.catalogue:
        raise ValueError("use a separate frozen intake before advancing the study")
    path = root / "intake" / "targeted.json"
    if path.exists():
        return
    summary = api.read(PARENT / f"round_summary_r{args.round - 1}.json")
    baseline = json.loads(store.read(summary["engineering"]["delivery"]["inputs"]))
    recon = baseline["reconstruction"]
    checks = json.loads(gzip.decompress(store.read(recon["derivations"])))
    grouping = targets(projects, work, checks)
    folder = root / "targeting"
    folder.mkdir(exist_ok=True)
    if not (folder / "eligible.json").exists():
        fetch_batch(folder, projects, grouping, parent, store, json.loads(store.read(baseline["editions"])))
    if api.read(folder / "tasks.json") != grouping:
        raise ValueError("target population drift")
    files, responses = {}, set()
    for directory in [folder, root / "directory"]:
        for file in sorted(directory.glob("*.json")):
            files[str(file.relative_to(root))] = store.put(file.read_bytes())
            if file.name == "routes.json":
                responses.update(r["sha256"] for r in api.read(file).values() if r.get("sha256"))
    key = files["targeting/eligible.json"]
    rows = json.loads(store.read(key))
    if not isinstance(rows, list) or any(r["sha256"] not in responses for r in rows):
        raise ValueError("unaccounted download")
    (root / "supplements").mkdir(exist_ok=True)
    api.save(root / "supplements", key, dict(sha256=key))
    path.parent.mkdir(exist_ok=True)
    api.save(path.parent, "targeted", dict(parent=parent["candidate_id"], cutoff=parent["cutoff"],
             sources=files, responses=sorted(responses), editions=key))


def public_indexes(queue, routes, projects, groups):
    from au_ree_v3.issuer_publication import index_url, recent_index_url
    from inputs import registry

    for i in sorted(groups):
        code = registry[i].listing_code
        if code:
            for fn in (index_url, recent_index_url):
                try:
                    url = fn(code)
                except ValueError:
                    continue
                api.add(projects, queue, routes, url, [i], "index", code)
        for url in api.values(projects, i, "issuer_website"):
            api.add(projects, queue, routes, url, [i], "issuer", code or "")


def catalogues(queue, routes, projects, groups, cas):
    from inputs import registry
    from urllib.parse import quote, urljoin

    for state, url in {
        "西澳大利亞州": "https://catalogue.data.wa.gov.au/api/3/action/package_search?q=WAMEX",
        "南澳大利亞州": "https://data.sa.gov.au/data/api/3/action/package_search?q=SARIG",
        "昆士蘭州": "https://www.data.qld.gov.au/api/3/action/package_search?q=QDEX",
        "新南威爾斯州": "https://data.nsw.gov.au/data/api/3/action/package_search?q=DIGS",
        "維多利亞州": "https://discover.data.vic.gov.au/api/3/action/package_search?q=GeoVic",
        "北領地": "https://geoscience.nt.gov.au/gemis/",
        "塔斯馬尼亞州": "https://www.mrt.tas.gov.au/",
    }.items():
        ids = [i for i in groups if registry[i].state == state]
        api.add(projects, queue, routes, url, ids, "directory")
        if state == "北領地":
            for i in sorted(ids):
                term = quote(projects[i]["name"].split(" Project")[0])
                api.add(projects, queue, routes, url + "server/api/discover/search/objects?query=" + term, [i], "discovery")
    for url in ("https://data.gov.au/data/api/3/action/package_search?q=rare+earth",
                "https://ecat.ga.gov.au/geonetwork/srv/eng/catalog.search#/search?any=rare%20earth"):
        api.add(projects, queue, routes, url, groups, "directory")
    for r in routes.values():
        if r["role"] != "issuer" or not r.get("sha256") or b"wp-json" not in cas.read(r["sha256"]):
            continue
        for term in ("resource", "rare", "metallurg", "study", "REE"):
            url = urljoin(r["final"], "/wp-json/wp/v2/media?search=" + term + "&mime_type=application%2Fpdf&per_page=100")
            api.add(projects, queue, routes, url, r["projects"], "media", r["code"], parent_sha=r["sha256"])


def fetch_batch(folder, projects, groups, parent, store, editions):
    """Each stage resumes from response records. New lookups use a fresh parent directory."""
    import shutil
    from au_ree_v3.scrapling_http import fetch_scrapling

    prior, restricted, queue = {}, {}, {}
    for directory in (folder.parent / "intake", folder.parent / "publishers" / parent["cutoff"]):
        prior.update(api.read(directory / "routes.json", {}))
        restricted.update(api.read(directory / "restrictions.json", {}))
    restricted.update(api.read(folder / "restrictions.json", {}))
    routes = api.read(folder / "routes.json", {})
    captures = api.read(folder / "editions.json", [])
    held = {item["sha256"] for item in editions}
    api.save(folder, "tasks", groups)

    def acquire(stage, limit, fetch=None):
        if queue:
            api.acquire((parent["cutoff"], store, queue, captures, routes, restricted,
                         lambda k, v: api.save(folder, k, v), lambda h: h if h in held else None, limit, "editions"),
                        stage, fetch=fetch)
            held.update(r["sha256"] for r in captures)

    public_indexes(queue, routes, projects, groups)
    acquire("indexed_research", 6)
    catalogues(queue, routes, projects, groups, store)
    acquire("public_catalogues", 2)
    for _ in range(3):
        expand(queue, routes, store, projects, prior)
        acquire("tenement_reports", 12)
    ranking = api.read(folder / "ranking.json")
    if ranking is None:
        ranking = leads(routes, prior, store, projects, groups, restricted, editions)
        api.save(folder, "ranking", ranking)
    pending = [r for r in ranking if r["url"] not in routes]
    while pending and shutil.disk_usage(folder).free > 245 * 2**20:
        queue.update((r["url"], r) for r in pending[:5])
        del pending[:5]
        acquire("targeted_documents", 11, fetch_scrapling)
    api.save(folder, "deferred", pending)
    if pending:
        raise OSError("insufficient staging space for pending documents")
    api.save(folder, "eligible", captures)
