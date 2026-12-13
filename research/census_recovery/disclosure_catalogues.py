"""Follow actual published links through registered exchange and issuer catalogues."""

from disclosure_intake import *
from au_ree_v3.census_discovery import child_links
from au_ree_v3.issuer_publication import parse_archive_index, recent_index_url
from urllib.parse import unquote


def rootname(pid):
    return re.split(
        r" (?:RE[E]|Scandium|Rare|Li[–-]|Mineral|Uranium|Kaolin|Critical|Niobium|Copper|Heavy|Project|—)",
        P[pid]["name"],
        maxsplit=1,
    )[0]


def anchors(pid):
    names = sorted(set(index_scope_aliases(reg[pid]) + (rootname(pid),)))
    ids = [t for v in values(pid, "tenements") for t in re.findall(r"(?<!\w)[A-Z]{1,3}\s*\d+(?:/\d+)?", v)]
    return dict(
        names=names,
        tenements=ids,
        issuer=reg[pid].developer,
        tickers=sorted(k for k, g in issuers.items() if pid in g),
    )


bindings = {i: anchors(i) for i in P}
pat = {
    i: re.compile(
        r"(?<![A-Za-z0-9])(?:"
        + "|".join(re.escape(t).replace(r"\ ", r"\W+") for t in b["names"] + b["tenements"] if len(t) > 2)
        + r")(?![A-Za-z0-9])",
        re.I,
    )
    for i, b in bindings.items()
}


def normal(s):
    return re.sub("[^a-z0-9]", "", s.lower())


def linkref(t, code, day=""):
    words = normal(t)
    for row in leads:
        if code and row["ticker"] != code:
            continue
        if day and row["index_time"]:
            from datetime import datetime
            from zoneinfo import ZoneInfo

            sydney = (
                datetime.fromisoformat(day).astimezone(ZoneInfo("Australia/Sydney")).date().isoformat()
                if "T" in day
                else day
            )
            if row["index_time"] != sydney:
                continue
        if normal(row["title"]) in words:
            return row["ref"]
    return ""


def archived(r):
    u = r["url"]
    h = r["sha256"]
    code = r["code"]
    rows = parse_archive_index(retain(h), code, int(u[-4:]))
    for row in rows:
        yield (
            "https://www.asx.com.au/asx/v2/statistics/displayAnnouncement.do?display=pdf&idsId="
            + row["document_id"],
            "archive_link",
            row["headline"],
            row["archive_day"],
        )


def records(r):
    if r["role"] == "archive":
        return list(archived(r))
    return list(child_links(r, retain(r["sha256"]), re.compile(".*")))


def prior_routes():
    old = read(D / "oxides/routes.json", {})
    pin = (D / "discovery.sha").read_text().strip()
    while pin:
        log = json.loads(oldstores[0].read(pin))
        pin = log.get("previous")
        old.update({r["url"]: r for r in log["routes"]})
    old.update(read(R / "search/routes.json", {}))
    old.update(read(R / "corporate/routes.json", {}))
    return old


def original_links():
    links = {}
    for row in leads:
        if row["index_time"]:
            h = row["index_sha256"]
            ticker = row["ticker"]
            rs = archived(dict(sha256=h, url=archive_index_url(ticker, int(row["index_time"][:4])), code=ticker))
            for u, role, t, day in rs:
                if t == row["title"] and day == row["index_time"]:
                    links[row["ref"]] = u
                    add(u, row["project_ids"], role, ticker, t, day, h, row["ref"])
        else:
            links[row["ref"]] = row["url_hint"]
    save("original_links", links)


if __name__ == "__main__":
    save("bindings", bindings)
    original_links()
    for code, pids in sorted(issuers.items()):
        add(recent_index_url(code), pids, "exchange", code)
        add(archive_index_url(code, 2023), pids, "archive", code)
    acquire("exchange_links")
    for r in list(routes.values()):
        if r["role"] != "issuer" or r["status"] != "FETCHED":
            continue
        for u, role, t, d in records(r):
            if role == "issuer" and re.search(
                r"reports?|annual|announcement|investor|presentations?|project|results", u + " " + t, re.I
            ):
                add(u, r["projects"], role, r["code"], t, d, r["sha256"])
    acquire("issuer_sections")
