"""Follow public issuer pages and actual resource report hyperlinks from the registered sites."""

import re
from urllib.parse import urljoin, urlsplit
from au_ree_v3.source_link_discovery import html_anchors
from au_ree_v3.sources import is_public_https_url
from restore_intake import p, z, cas, obtain


def extract(doc):
    for href, title in html_anchors(cas.read(doc["sha256"]), doc["final_url"], "a[href]"):
        u = urljoin(doc["final_url"], href).split("#")[0]
        if not is_public_https_url(u) or re.search("token=|signature=|key=|auth=", u, re.I):
            continue
        pdf = bool(re.search(r"\.pdf\b", u, re.I))
        label = " ".join([title, href.split("/")[-1]])
        if pdf and re.search(
            "resource|annual|quarter|report|study|[Rr]are|JORC|presentation|REE|oxide|mineral", label, re.I
        ):
            kind = "report"
        elif (
            not pdf
            and re.search("annual|presentation|announcement|investor dashboard|resources|rare earth", title, re.I)
            and urlsplit(u).hostname == urlsplit(doc["final_url"]).hostname
        ):
            kind = "section"
        else:
            continue
        yield dict(url=u, role=kind, project_ids=doc["project_ids"], parent=doc["sha256"], title=title)


if __name__ == "__main__":
    while True:
        routes = z.read(p / "routes.json")
        work = {
            new["url"]: new
            for doc in routes.values()
            if doc["role"] in ("issuer", "section") and doc["status"] == "FETCHED"
            for new in extract(doc)
            if new["url"] not in routes
        }
        if not work:
            break
        obtain(list(work.values()))
