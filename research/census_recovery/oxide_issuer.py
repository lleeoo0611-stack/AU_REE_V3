"""Search registered publishers' public report catalogues, including historical issuers."""

from oxide_intake import *
from au_ree_v3.census_discovery import child_links
from urllib.parse import unquote


def harvest():
    for pid, p in P.items():
        for site in values(pid, "issuer_website") + (
            ["https://www.alkane.com.au"] if pid in issuers["ASM"] else []
        ):
            site = site.rstrip("/")
            media = site + "/wp-json/wp/v2/media?search="
            if any(routes.get(media + x, {}).get("status") == "FETCHED" for x in ("resource", "dubbo")):
                for search in ("", "&search=resource", "&search=rare", "&search=annual"):
                    enqueue(
                        site + "/wp-json/wp/v2/media?mime_type=application%2Fpdf&per_page=100" + search,
                        [pid],
                        "issuer",
                    )
                if pid in issuers["ASM"]:
                    for word in ("jorc", "dubbo", "toongi", "resource", "annual", "study"):
                        enqueue(media + word + "&per_page=100", [pid], "issuer")
            for path in ["/investors/annual-reports/", "/investors/asx-announcements/"]:
                enqueue(site + path, [pid], "issuer")
    acquire("issuer_technical_register")


def leads():
    out = {}
    for u, r in {**known, **routes}.items():
        if r["role"] != "issuer" or not set(r["projects"]) & set(P) or not r.get("sha256"):
            continue
        h = r["sha256"]
        s = C if C.path(h).is_file() else held(h)
        if not s:
            continue
        b = s.read(h)

        def match(url, name, at):
            if not url or url in known or url in blocked or url in routes:
                return
            text = unquote(name + " " + url.split("/")[-1]).replace("-", " ").replace("_", " ")
            weight = 16 * bool(
                re.search(
                    "(?i)rare.earth|ore.reserve|mineral.resource|TREO|JORC|NdPr|MRE|oxide|Wolverine|Toongi|Dubbo",
                    text,
                )
            )
            weight += 11 * bool(
                re.search(
                    "(?i)scoping.study|resource (?:and|statement|increas|estimate|update)|resource.{0,10}reserve|\bREE\b",
                    text,
                )
            )
            weight += 7 * bool(
                re.search(
                    "(?i)annual.report|financial.report|report.to.shareholders|202[456].*(?:presentation|update)",
                    text,
                )
            )
            if re.search(
                "(?i)monitor|review|compliance|minutes|notice.of|appendix.3|environment|water|audit|^annual.general.meet",
                text,
            ):
                return
            if not weight:
                return
            out[url] = dict(
                name=name, projects=sorted(set(r["projects"]) & set(P)), parent=h, instant=at, weight=weight
            )

        try:
            if "/wp-json" in u:
                for v in json.loads(b):
                    if v.get("mime_type") == "application/pdf":
                        match(v["source_url"], v["title"]["rendered"], v["date"])
            else:
                for url, t, title, at in child_links(r, b, re.compile(".*")):
                    if t == "pdf":
                        match(url, title, at)
        except (ValueError, KeyError, AttributeError, TypeError):
            continue
    return out


if __name__ == "__main__":
    harvest()
    q = leads()
    save("issuer_pdf_leads", q)
    counts = collections.Counter()
    print("publisher links", len(q), flush=True)
    while q:
        u = min(q, key=lambda u: (counts[tuple(q[u]["projects"])], -q[u]["weight"], u))
        row = q.pop(u)
        counts[tuple(row["projects"])] += 1
        add(u, row["projects"], "pdf", title=row["name"], instant=row["instant"], parent_sha=row["parent"])
        if sum(v.get("size", 0) for v in routes.values()) > 295 * 1024 * 1024:
            break
        if len(queue) == 4 or not q:
            acquire("publisher_pdf", 17)
