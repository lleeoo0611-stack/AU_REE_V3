"""Retrieve linked issuer reports; retain all data-bearing routes and archive references."""

from disclosure_catalogues import *
from au_ree_v3.issuer_publication import parse_weblink_archive
from collections import Counter

prior = prior_routes()


def all_indices():
    seen = set()
    for log in [routes, prior]:
        for r in log.values():
            h = r.get("sha256")
            if not h or r["role"] not in ("archive", "issuer", "exchange") or r["status"] != "FETCHED":
                continue
            codes = issuers.get(r["code"], set())
            ids = tuple(sorted((set(r["projects"]) & set(P)) | codes))
            if not ids or (h, ids) in seen:
                continue
            seen.add((h, ids))
            if not retain(h):
                continue
            try:
                rows = records(r)
            except (ValueError, AttributeError, UnicodeError, TypeError, KeyError):
                continue
            yield r, ids, rows


def plan():
    indexes = collections.defaultdict(list)
    for r, ids, rows in all_indices():
        h = r["sha256"]
        for u, role, text, day in rows:
            if role == "issuer":
                continue
            if day[:10] > cutoff:
                continue
            coded = linkref(text, r["code"], day)
            name = text + " " + unquote(urlsplit(u).path.rsplit("/", 1)[-1]).replace("-", " ")
            named = [i for i in ids if pat[i].search(name)]
            if re.search(
                r"\b(?:annual.{0,4}general|rights.issue|prospectus|notice.of.meeting|appendix.3|change.of.director|annual.meeting)\b",
                name,
                re.I,
            ):
                continue
            type_ = (
                "matched_title"
                if coded
                else "named_property"
                if named
                else "technical_report"
                if re.search(
                    r"\b(?:rare.?earths?|MRE|HREE|TREO|JORC|REE|NdPr|REO|monazite|resource\w*.(?:and |& )?(?:reserves?|estimat\w+|statement|update)|reserves?.and.(?:mineral.)?resource\w*)\b",
                    name,
                    re.I,
                )
                else "annual"
                if re.search(
                    r"annual.report|report.to.shareholders|annual.*financial.report|(?:202[0-6]|FY\d\d)[^A-Za-z]*AR\b",
                    name,
                    re.I,
                )
                else None
            )
            if not type_:
                continue
            if type_ == "annual" and re.search(r"20(?:0\d|1\d|2[01])\b", name):
                continue
            indexes[u].append(
                dict(
                    pids=ids,
                    named=named,
                    code=r["code"],
                    role=role,
                    source=h,
                    title=text,
                    date=day,
                    ref=coded,
                    kind=type_,
                )
            )
            if role != "pdf" or prior.get(u, {}).get("status") == "PUBLIC_CAPTURED":
                continue
            add(u, ids, role, r["code"], text, day, h, coded)
    save("candidates", indexes)
    print(
        "catalogue",
        len(indexes),
        "pdf queue",
        len(queue),
        Counter(urlsplit(u).hostname for u in queue),
        flush=True,
    )


if __name__ == "__main__":
    plan()
    save("plan", queue)
    if "--download" in sys.argv:
        acquire("published_reports", 21)
