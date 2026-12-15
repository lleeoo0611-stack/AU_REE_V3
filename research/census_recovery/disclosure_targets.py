"""Order public document requests by missing operands. Never select research values here."""

import re
from collections import defaultdict, Counter
from urllib.parse import unquote, urlsplit

if __package__:
    from . import public_intake as api
else:
    import public_intake as api


def targets(projects, missing, calculations, *, include_partial=False):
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
        if include_partial and cells["mre_scope"]["entries"] and oxides & gaps:
            whole = True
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


# Titles and filenames are discovery hints only. In particular a company ending
# in "Resources" is not an estimate, and an issuer link is not a project match.
REE = re.compile(r"\b(?:REEs?|TREO|HREE|REO|Nd\s?Pr|monazite|xenotime|terbium)\b|rare earth", re.I)
ESTIMATE = re.compile(r"\b(?:MRE|JORC|inferred|indicated)\b|(?:mineral|maiden) resources?(?=\b|\d)|"
                      r"\bresources? (?:estimate|statement|update|upgrade|restatement)", re.I)
COMPOSITION = re.compile(r"\boxides?\b|distribution|composition|\b(?:Tb4O7|terbium|assays?)\b", re.I)
TECHNICAL = re.compile(r"\b(?:DFS|BFS|PFS|resource)(?=\b|\d)|metallurg|feasibility|scoping (?:study|requirements)|"
                       r"annual report|technical report|investor presentation|initiation report|prospectivity|"
                       r"corporate presentation|exploration results", re.I)
EXCLUDE = re.compile(r"privacy policy|whistle[ -]?blower|governance|remuneration|dividend|"
                     r"notice of meeting|change of director|proxy form|prospectus|water management", re.I)
SECTION = re.compile(r"\b(?:announcements?|presentations?|technical reports?|company reports?|"
                     r"annual reports?|investor reports?|exploration results|financial reports)\b", re.I)


def label_for(url, title):
    from html import unescape
    value = unescape(str(title or "")) + " " + unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    # An acronym plural such as REEs is one term even in a CamelCase PDF name.
    value = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])(?![A-Z]s(?:\b|[A-Z_]))", " ", value)
    value = re.sub(r"[\s._-]+", " ", value)
    return re.sub(r"\bMineral Resources (?:Limited|Ltd)\b", "", value, flags=re.I)


def topics(label):
    return {name for name, pattern in (("ree", REE), ("estimate", ESTIMATE), ("composition", COMPOSITION),
                                       ("technical", TECHNICAL)) if pattern.search(label)}


def metadata_pages(routes):
    """Parse identical issuer responses once without losing any associated projects."""
    unique = {}
    for row in routes.values():
        if row.get("status") != "FETCHED" or row["role"] not in {"index", "media"}:
            continue
        key = row["role"], row["code"], row["sha256"]
        saved = unique.setdefault(key, dict(row, projects=[]))
        saved["projects"] = sorted(set(saved["projects"]) | set(row["projects"]))
    return unique.values()


def needs_by_topic(group):
    operands = group["operands"]
    return (group.get("oxide_panel") or any(k.startswith("el_") for k in operands),
            group.get("resource_window") or any(k.endswith("_treo_grade") for k in operands))


def priority_tier(group, signals, named):
    oxide, grade = needs_by_topic(group)
    direct = (oxide and "composition" in signals) or (grade and "estimate" in signals)
    if "ree" in signals:
        return 4 if direct or named else 3
    if direct and named:
        return 3
    return 2 if direct or named else 1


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
    """Order by document relevance, then unique upstream needs per estimated MiB."""
    successes, requests, volume = Counter(), Counter(), Counter()
    for row in prior.values():
        if row["role"] != "pdf":
            continue
        host = urlsplit(row["url"]).hostname
        requests[host] += 1
        if row.get("receipt"):
            volume[host] += row.get("size", 0)
            if not row.get("already_held"):
                successes[host] += 1

    def score(row):
        host = urlsplit(row["url"]).hostname
        signals = topics(label_for(row["url"], row.get("title")))
        named = row.get("named", [])
        tiers = {i: priority_tier(groups[i], signals, i in named) for i in row["projects"] if i in groups}
        # A missing estimate is one upstream need, not 25 hypothetical outputs.
        # One unqualified issuer link gets no bonus for representing many mines.
        demand = max((1 + len(groups[i]["operands"]) for i in tiers), default=0)
        avg = volume[host] / (max(1, successes[host]) * 1048576)
        row.update(demand=demand, previous_successes=successes[host], previous_attempts=requests[host],
                   topics=sorted(signals), tier=max(tiers.values(), default=0))
        row["priority"] = round(demand * (1 + successes[host]) / (2 + requests[host]) / max(1, avg), 6)
        return -row["tier"], -row["priority"], row["url"]

    return sorted(pending.values(), key=score)


def publisher_links(routes, prior, cas, projects, groups, restricted, editions):
    seen = routes.keys() | prior.keys() | {e["url"] for e in editions}
    subset = {k: projects[k] for k in groups}
    pages = [r for r in (prior | routes).values() if r["role"] == "issuer" and r.get("sha256")
             and cas.path(r["sha256"]).is_file() and groups.keys() & set(r.get("projects", []))]
    return api.schedule_links(subset, pages, cas, seen, restricted)


def sections(links):
    """Follow one level of issuer navigation. The caller bounds the traversal."""
    for row in links:
        label = label_for(row["url"], row["title"])
        targeted = SECTION.search(label) or ESTIMATE.search(label) or REE.search(label)
        if row["role"] == "issuer" and targeted and not EXCLUDE.search(label):
            yield row


def leads(routes, prior, cas, projects, groups, restricted, editions):
    from descriptive_evidence import names
    seen = routes.keys() | prior.keys() | {e["url"] for e in editions}
    subset = {k: projects[k] for k in groups}
    pending = {}

    def offer(row, url, title, day, parents):
        label = label_for(url, title)
        if url in seen or EXCLUDE.search(label) or urlsplit(url).hostname in restricted:
            return
        if not topics(label):
            return
        named = [i for i in row["projects"] if i in subset and names(i).search(label)]
        for parent in parents:
            api.add(subset, pending, seen, url, named or row["projects"], "pdf",
                    row["code"], title or "", day, parent)
        if url in pending:
            item = pending[url]
            item["named"] = sorted(set(item.get("named", [])) | set(named))
            if item["named"]:
                item["projects"] = item["named"]

    for row in metadata_pages(routes):
        try:
            files = list(public_files(row, cas.read(row["sha256"])))
        except (ValueError, KeyError, TypeError):
            continue
        for url, title, day in files:
            offer(row, url, title, day, [row["sha256"]])
    for row in publisher_links(routes, prior, cas, projects, groups, restricted, editions):
        if row["role"] == "pdf":
            offer(row, row["url"], row["title"], row["instant"], row["parents"])
    return prioritize(groups, pending, prior | routes)


def page_signals(project, needs, document):
    """Find same-page discovery signals only. No statement or measurement is admitted here."""
    pages = set(document["aliases"].get(project, []))
    roles = document["roles"]
    signals = set()
    oxide, grade = needs_by_topic(needs)
    if grade:
        signals.update(roles.get("statement", []))
    if oxide:
        signals.update(row[0] for row in roles.get("oxide", []))
    return sorted(pages & signals)


def conversion(groups, captures, held, index, gains):
    """Trace verified inventory to index hints and actual primary evidence, counted independently."""
    routed = defaultdict(set)
    for row in captures:
        for i in set(row["project_ids"]) & groups.keys():
            routed[i].add(row["sha256"])
    fresh = {r["sha256"] for r in captures if r["sha256"] in index} - held
    primary = {k: r["entry"]["evidence"]["sha256"] for k, r in gains.items()}
    projects = {}
    for i, needs in groups.items():
        hashes = routed[i] & fresh
        named = {h for h in hashes if index[h]["aliases"].get(i)}
        pages = {h: hits for h in sorted(named) if (hits := page_signals(i, needs, index[h]))}
        fields = set(needs["affected"]) | needs["operands"].keys()
        added = {k: h for (pid, k), h in primary.items() if pid == i}
        projects[i] = dict(captured=sorted(routed[i]), new_pdf=sorted(hashes), named=sorted(named),
                           same_page=pages, target_additions=sorted(added.keys() & fields),
                           new_primary=sorted(k for k, h in added.items() if h in fresh))
    reach = {k: sum(bool(p[k]) for p in projects.values()) for k in
             ("captured", "new_pdf", "named", "same_page", "target_additions", "new_primary")}
    return dict(projects=projects, reach=reach, new_pdf=len(fresh), additions=len(gains),
                new_primary=sum(h in fresh for h in primary.values()))


def intake_metrics(pin, inputs, store, index, gains):
    import json

    def read(key):
        return json.loads(store.read(key))

    previous = read(inputs["previous_inputs_sha256"])
    held = {r["sha256"] for r in read(previous["editions"])}
    return conversion(read(pin["sources"]["targeting/tasks.json"]), read(pin["editions"]), held, index, gains)


def activate(path, parent, view, store, rules):
    pin = api.read(path)
    if pin["parent"] != parent["candidate_id"] or pin["cutoff"] != parent["cutoff"]:
        raise ValueError("target plan belongs to another study")
    for key in pin["sources"].values():
        store.read(key)
    for h in pin["responses"]:
        store.read(h)
    if not hasattr(view, "reconstruction"):
        raise ValueError("targeted capture requires reconstruction")
    enable_sections(view, rules)


def enable_sections(view, rules):
    """Offline reconstruction inherits section review, never the previous capture request."""
    from hashlib import sha256
    import json
    from pathlib import Path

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
    grouping = targets(projects, work, checks, include_partial=True)
    folder = root / "targeting"
    folder.mkdir(exist_ok=True)
    if not (folder / "eligible.json").exists():
        fetch_batch(folder, projects, grouping, parent, store, baseline)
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


def catalogues(queue, routes, projects, groups, cas, restricted=()):
    from inputs import registry
    from urllib.parse import quote, urljoin
    from descriptive_evidence import short_name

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
    reached = {i for r in routes.values() if r.get("receipt") and not r.get("already_held") for i in r["projects"]}
    for r in routes.values():
        if r["role"] != "issuer" or not r.get("sha256"):
            continue
        ids = groups.keys() & set(r["projects"])
        if not ids:
            continue
        if urlsplit(r["final"]).hostname in restricted or b"wp-json" not in cas.read(r["sha256"]):
            continue
        terms = {term: set(ids) for term in ("resource", "rare", "metallurg", "study", "REE")}
        for i in sorted(ids - reached):
            name = short_name(registry[i])
            if len(name) >= 4:
                terms.setdefault(name, set()).add(i)
        for term, members in terms.items():
            url = urljoin(r["final"], "/wp-json/wp/v2/media?search=" + quote(term, safe="")
                          + "&mime_type=application%2Fpdf&per_page=100")
            api.add(projects, queue, routes, url, members, "media", r["code"], parent_sha=r["sha256"])


def prior_intake(baseline, store, cutoff):
    """Reuse sealed same-day attempts, even across intermediate reconstruction runs."""
    import json

    routes, blocked, publishers, seen = {}, {}, {}, set()
    while baseline.get("cutoff") == cutoff:
        captures = baseline["captures"]
        for path, key in captures.items():
            if path.endswith("routes.json"):
                publishers = json.loads(store.read(key)) | publishers
            elif path.endswith("restrictions.json"):
                blocked.update(json.loads(store.read(key)))
        if citations := captures.get("citations.json"):
            pin = json.loads(store.read(citations))
            if pin["parent"] != baseline["parent"]:
                raise ValueError("inconsistent citation history")
            files = pin["files"]
            if "routes.json" in files:
                routes = json.loads(store.read(files["routes.json"])) | routes
            if "restrictions.json" in files:
                blocked.update(json.loads(store.read(files["restrictions.json"])))
        if previous := captures.get("targeted.json"):
            pin = json.loads(store.read(previous))
            if pin["parent"] != baseline["parent"] or pin["cutoff"] != cutoff:
                raise ValueError("inconsistent intake history")
            for path, key in sorted(pin["sources"].items()):
                if path.endswith("/routes.json"):
                    routes = json.loads(store.read(key)) | routes
                elif path.endswith("/restrictions.json"):
                    blocked.update(json.loads(store.read(key)))
        if not (key := baseline.get("previous_inputs_sha256")):
            break
        if key in seen:
            raise ValueError("cyclic intake history")
        seen.add(key)
        baseline = json.loads(store.read(key))
    return routes, blocked, publishers


def request_sections(folder, routes, prior, store, projects, groups, restricted, editions):
    """Freeze one navigation step before any child fetch so resuming cannot expand its depth."""
    planned = api.read(folder / "navigation.json")
    if planned is None:
        links = publisher_links(routes, prior, store, projects, groups, restricted, editions)
        planned = list(sections(links))
        api.save(folder, "navigation", planned)
    return {r["url"]: r for r in planned if r["url"] not in routes}


def fetch_batch(folder, projects, groups, parent, store, baseline):
    """Each stage resumes from response records. New lookups use a fresh parent directory."""
    import json, shutil
    from au_ree_v3.scrapling_http import fetch_scrapling

    editions = json.loads(store.read(baseline["editions"]))
    reused, restricted, prior = prior_intake(baseline, store, parent["cutoff"])
    queue = {}
    for directory in (folder.parent / "intake", folder.parent / "publishers" / parent["cutoff"]):
        prior.update(api.read(directory / "routes.json", {}))
        restricted.update(api.read(directory / "restrictions.json", {}))
    restricted.update(api.read(folder / "restrictions.json", {}))
    routes = api.read(folder / "routes.json", {})
    captures = api.read(folder / "editions.json", [])
    held = {item["sha256"] for item in editions + captures}
    api.save(folder, "tasks", groups)

    def acquire(stage, limit, fetch=None):
        if queue:
            api.acquire((parent["cutoff"], store, queue, captures, routes, restricted,
                         lambda k, v: api.save(folder, k, v), lambda h: h if h in held else None, limit, "editions"),
                        stage, fetch=fetch)
            held.update(r["sha256"] for r in captures)

    # Never append a previous capture to this batch. Reuse its metadata for new links.
    public_indexes(queue, reused | routes, projects, groups)
    acquire("indexed_research", 6)
    catalogues(queue, reused | routes, projects, groups, store, restricted)
    acquire("public_catalogues", 2)
    for _ in range(3):
        expand(queue, reused | routes, store, projects, prior)
        acquire("tenement_reports", 12)
    queue.update(request_sections(folder, reused | routes, prior, store, projects, groups, restricted, editions))
    acquire("issuer_sections", 6)
    ranking = api.read(folder / "ranking.json")
    if ranking is None:
        ranking = leads(reused | routes, prior, store, projects, groups, restricted, editions)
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


# Citation history is a retrieval aid. Never derive the issuer, scope or date of a
# child document from a parent, even when the URL is an official dated path.
def citation_pages(store, sha, pages, cutoff):
    """Keep physical page, link and neighbouring printed words. No OCR date guessing."""
    import fitz
    from evidence_links import DAY, explicit_day, folded

    dates, links = [], []
    with fitz.open(stream=store.read(sha),filetype="pdf") as doc:
        for pg,raw in enumerate(pages,1):
            lines = raw.splitlines()
            for n,line in enumerate(lines):
                if not DAY.search(line):
                    continue
                label = folded(" ".join(lines[max(0,n-1):n+2]))
                if not re.search(r"(?i)\b(?:ASX|announc\w*|releases?|reports?|refer\w*)\b",label) or not topics(label):
                    continue
                for date in DAY.findall(line):
                    try:
                        day = explicit_day(date)
                    except ValueError:
                        continue
                    if day <= cutoff:
                        dates.append(dict(page=pg,line=n+1,day=day,label=label))
            if not topics(raw) or pg>len(doc):
                continue
            for annotation in doc[pg-1].get_links():
                url = annotation.get("uri","")
                if not url.startswith("https://") or len(url)>2048:
                    continue
                box = annotation["from"]
                quote = folded(doc[pg-1].get_textbox(fitz.Rect(0,box.y0-14,doc[pg-1].rect.width,box.y1+14)))
                links.append(dict(page=pg,url=url,quote=quote[:600]))
    return dict(dates=dates,links=links)


def citation_history(base,store):
    """Keep previous editions across frozen dates. A new cutoff does not erase a host restriction."""
    import json

    routes,blocked,seen = {},{},set()
    while base:
        old,restricted,publishers = prior_intake(base,store,base["cutoff"])
        routes = publishers | old | routes
        blocked.update(restricted)
        day = base["cutoff"]
        while base and base["cutoff"]==day:
            pointer = base.get("previous_inputs_sha256")
            if not pointer:
                return routes,blocked
            if pointer in seen:
                raise ValueError("cyclic source inventory")
            seen.add(pointer)
            base = json.loads(store.read(pointer))
    return routes,blocked


def original_url(url, domains):
    """Only direct public PDFs on known hosts or validated public exchange file identifiers."""
    from au_ree_v3.issuer_publication import file_url
    try:
        parts = urlsplit(url)
        if not api.is_public_https_url(url) or parts.username or parts.password or parts.port not in (None,443):
            return
    except ValueError:
        return
    if parts.hostname in {"asx.api.markitdigital.com","cdn-api.markitdigital.com"}:
        match = re.fullmatch(r"/(?:apiman-gateway/ASX/)?asx-research/1\.0/file/(\d+-\d+-[A-Za-z0-9]+)(?:&v=[A-Za-z0-9]+)?",parts.path)
        if match:
            return file_url(match[1])
    if parts.hostname in domains and parts.path.lower().endswith(".pdf") and not parts.query:
        return parts._replace(fragment="").geturl()


def citation_domains(editions):
    return {urlsplit(e["final_url"]).hostname for e in editions} | {
        "announcements.asx.com.au", "wcsecure.weblink.com.au"
    }


def cited_dates(routes, store):
    by_day = defaultdict(list)
    for row in metadata_pages(routes):
        if row["role"]!="index":
            continue
        try:
            for url,label,day in public_files(row,store.read(row["sha256"])):
                by_day[row["code"],day[:10]].append((url,label,row["sha256"]))
        except (ValueError,KeyError,TypeError):
            continue
    return by_day


def matching_references(doc, origins, by_day):
    from descriptive_evidence import PROJECTS, names

    yield from doc["links"]
    for item in doc["dates"]:
        for pid in sorted(doc["pages"].get(str(item["page"]), origins)):
            code = PROJECTS[pid].listing_code
            matches = by_day.get((code,item["day"]),[])
            for url,title,index in matches:
                if topics(title) and (names(pid).search(title) or topics(title)&topics(item["label"])):
                    yield dict(page=item["page"],url=url,quote=title,index=index,day=item["day"],ids=[pid])


def citation_plan(documents, editions, projects, routes, restricted, store):
    """Resolve dated citations against archived issuer indexes and original PDF annotations."""
    from descriptive_evidence import names

    domains = citation_domains(editions)
    known = {e[k] for e in editions for k in ("url", "final_url")}
    by_day = cited_dates(routes, store)
    queue, ledger = {}, []
    for h, doc in sorted(documents.items()):
        origins = set(doc["projects"])
        for item in matching_references(doc, origins, by_day):
            pg = item["page"]
            page_ids = set(doc["pages"].get(str(pg),[]))
            named = [p for p in sorted(origins|page_ids) if names(p).search(item["quote"])]
            ids = item.get("ids") or named or sorted(origins & page_ids or origins)
            ids = [p for p in ids if p in projects]
            link = original_url(item["url"],domains)
            reason = "no direct public file"
            if link and ids:
                if link in known:
                    reason = "already held"
                elif link in routes or urlsplit(link).hostname in restricted:
                    reason = "previous attempt or host restriction"
                elif not (topics(item["quote"]) or (page_ids and re.search(r"(?i)announc|release|report|refer",item["quote"]))):
                    reason = "no technical citation"
                else:
                    reason = "requested"
                    for ref in [h] + ([item["index"]] if item.get("index") else []):
                        api.add(projects,queue,{},link,ids,"pdf",title=item["quote"],parent_sha=ref,
                                ref=f"{h}#{pg}")
            ledger.append(dict(source=h,page=pg,projects=ids,target=link,reason=reason,index=item.get("index")))
    return queue, ledger


def citation_documents(root, jobs, rows, base, version, cutoff):
    import json
    from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
    from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache

    store = jobs.store
    index = {r["result"]["sha256"]:r["result"] for key in base["checkpoints"]["index"].values()
             if (r:=json.loads(store.read(key)))}
    survey = CensusSourceSurvey(rows,root/"cas")
    docs = {}
    with using_pdf_parse_cache(root/"views"):
        for h,eds in sorted(survey.editions.items()):
            data,_ = jobs.run("citations",[h,version,cutoff],
                lambda: citation_pages(store,h,survey.pages(h),cutoff))
            pages = defaultdict(list)
            for pid,numbers in index[h]["aliases"].items():
                for pg in numbers:
                    pages[str(pg)].append(pid)
            docs[h] = dict(**data,projects=sorted({p for e in eds for p in e["project_ids"]}),pages=pages)
    return docs


def follow_citations(root, parent, work, jobs, base):
    """A closed set of public references, resumable before freeze and network-free afterwards."""
    import json,shutil
    from pathlib import Path
    from hashlib import sha256
    from au_ree_v3.scrapling_http import fetch_scrapling

    folder = root/"citations"
    folder.mkdir(exist_ok=True)
    store = jobs.store
    if (root/"intake/citations.json").is_file():
        receipt = api.read(root/"intake/citations.json")
        if receipt["parent"]!=parent["candidate_id"] or receipt["editions"]!=base["editions"]:
            raise ValueError("sealed citation inventory mismatch")
        for key in receipt["files"].values():
            store.read(key)
        if receipt["captures"]:
            store.read(receipt["captures"])
        return receipt["captures"]
    version = sha256(Path(__file__).read_bytes()).hexdigest()
    pin = dict(parent=parent["candidate_id"],editions=base["editions"],reader=version)
    if api.read(folder/"identity.json",pin)!=pin:
        raise ValueError("citation batch inputs changed")
    api.save(folder,"identity",pin)

    projects = {p["project_id"]:p for p in parent["projects"] if any(i==p["project_id"]for i,_ in work)}
    rows = json.loads(store.read(base["editions"]))
    prior,restricted = citation_history(base,store)
    restricted.update(api.read(folder/"restrictions.json",{}))
    plan = api.read(folder/"plan.json")
    if plan is None:
        docs = citation_documents(root, jobs, rows, base, version, parent["cutoff"])
        plan,ledger = citation_plan(docs,rows,projects,prior,restricted,store)
        api.save(folder,"ledger",ledger)
        api.save(folder,"positions",jobs.used.pop("citations",{}))
        api.save(folder,"plan",plan)
    domains = citation_domains(rows)
    for url, item in plan.items():
        if url != item.get("url") or original_url(url, domains) != url or item["role"] != "pdf":
            raise ValueError("invalid saved citation route")
    routes = api.read(folder/"routes.json",{})
    captures = api.read(folder/"editions.json",[])
    known = {e["sha256"] for e in rows}
    queue = {u:r for u,r in sorted(plan.items()) if u not in routes}
    if queue:
        if shutil.disk_usage(folder).free < 64*2**20:
            raise OSError("insufficient space for citation intake")
        api.acquire((parent["cutoff"],store,queue,captures,routes,restricted,
                    lambda k,v:api.save(folder,k,v),lambda h:h if h in known else None,12,"editions"),
                    "cited_originals",fetch=fetch_scrapling)
    # A crash after recording a PDF but before its route cannot add a second copy.
    if set(routes) != set(plan):
        raise ValueError("incomplete citation routes")
    unique = {r["receipt"]:r for r in routes.values() if r.get("receipt")}
    selected = list({r["receipt_sha256"]:r for r in captures if r["receipt_sha256"] in unique}.values())
    if len(selected)!=len(unique):
        raise ValueError("incomplete capture inventory")
    key = store.put(json.dumps(selected,sort_keys=True).encode()) if selected else None
    files = {f.name:store.put(f.read_bytes())for f in sorted(folder.glob("*.json"))}
    (root/"intake").mkdir(exist_ok=True)
    api.save(root/"intake","citations",dict(**pin,files=files,captures=key))
    api.save(folder,"closed",dict(captures=key))
    return key
