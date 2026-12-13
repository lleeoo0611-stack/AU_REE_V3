"""Parse issuer-published historical indexes and authority query results without executing page code."""

from disclosure_reports import *
from au_ree_v3.source_link_discovery import html_anchors
from urllib.parse import quote, urljoin
from html import unescape
import math


def paginate():
    for r in list(routes.values()):
        if r["role"] == "geoscience":
            add(
                "https://geoscience.nt.gov.au/gemis/server/api/discover/search/objects?query=" + quote(r["title"]),
                r["projects"],
                "registry",
                title=r["title"],
                parent_sha=r.get("sha256", ""),
            )
        if r["role"] != "weblink" or not r.get("sha256") or "pageNumber=1&" not in r["url"]:
            continue
        n = re.search(rb'"totalHeadlines":(\d+)', retain(r["sha256"]))
        if n:
            for page in range(2, 1 + math.ceil(int(n[1]) / 20)):
                add(
                    r["url"].replace("pageNumber=1&", f"pageNumber={page}&"),
                    r["projects"],
                    "weblink",
                    r["code"],
                    r["title"],
                    r["instant"],
                    r["sha256"],
                )


def links(r):
    body = retain(r["sha256"])
    if r["role"] == "weblink":
        for row in parse_weblink_archive(body, r["code"], r["title"], int(r["instant"]), ZONE):
            yield row["url"], row["headline"], row["archive_day"]
    if r["role"] == "issuer" and "app.sharelinktechnologies.com" == urlsplit(r["url"]).hostname:
        for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", body.decode("utf-8", "replace"), re.S | re.I):
            cells = [
                " ".join(unescape(re.sub(r"<[^>]*>", "", m)).split())
                for m in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S | re.I)
            ]
            if len(cells) >= 4 and re.fullmatch(
                "https://app.sharelinktechnologies.com/announcement-preview/asx/[0-9a-f]+", cells[3]
            ):
                yield cells[3], cells[1], cells[0][:10]


def linked():
    rows = {}
    for r in list(routes.values()):
        if (
            not r.get("sha256")
            or r["channel"] not in ("supplementary_indices", "historical_indices")
            or r["role"] not in ("issuer", "weblink")
        ):
            continue
        try:
            docs = list(links(r))
        except (KeyError, ValueError, TypeError):
            continue
        for url, text, day in docs:
            if day > cutoff:
                continue
            match = linkref(text, r["code"], day)
            named = [i for i in r["projects"] if pat[i].search(text)]
            report = bool(
                re.search(
                    r"(?i)annual report|annual financial report|resources? (?:and ore )?reserves?|(?:mineral|ore|updated|maiden) resource|JORC|REEs?\b|rare earths?|monazite",
                    text,
                )
            )
            if not match and not named and (not report or day < "2022-01-01"):
                continue
            if re.search("(?i)annual general|meeting notice", text):
                continue
            rows[url] = dict(
                code=r["code"],
                source=r["sha256"],
                pids=r["projects"],
                ref=match,
                title=text,
                date=day,
                named=named,
            )
            add(url, r["projects"], "viewer", r["code"], text, day, r["sha256"], match)
    save("embedded", rows)
    print(
        "linked",
        len(rows),
        Counter(x["code"] for x in rows.values()),
        [x["ref"] for x in rows.values() if x["ref"]],
        flush=True,
    )


def nt_titles():
    rows = {}
    for r in list(routes.values()):
        if r["role"] != "registry" or not r.get("sha256"):
            continue
        try:
            raw = json.loads(retain(r["sha256"]))
        except ValueError:
            continue
        for record in raw.get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", []):
            item = record.get("_embedded", {}).get("indexableObject", {})
            text = item.get("name", "")
            if not any(pat[i].search(text) for i in r["projects"]):
                continue
            for link in item.get("metadata", {}).get("dc.identifier.uri", []):
                u = link["value"]
                add(u, r["projects"], "authority_record", title=text, parent_sha=r["sha256"])
                rows[u] = dict(source=r["sha256"], pids=r["projects"], title=text)
    save("tenement_titles", rows)


if __name__ == "__main__":
    paginate()
    acquire("historical_indices")
    linked()
    nt_titles()
    if "--download" in sys.argv:
        acquire("issuer_report_links", 19)
