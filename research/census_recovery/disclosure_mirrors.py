"""Collect issuer-bound embedded reports, historical names, and government tenement report indexes."""

from disclosure_reports import *
from au_ree_v3.issuer_publication import weblink_archive_feed, IssuerFrames
from urllib.parse import quote


def expand():
    for r, ids, _ in all_indices():
        if r["role"] != "issuer":
            continue
        b = retain(r["sha256"])
        codes = sorted(set(k for pid in ids for k in bindings[pid]["tickers"]))
        code = codes[0] if len(codes) == 1 else ""
        frames = IssuerFrames()
        frames.feed(b.decode("utf-8", "replace"))
        for u in frames.sources:
            if not re.search(
                r"^https://(?:wcsecure\.weblink\.com\.au/[Cc]lients/.*(?:[Hh]eadline|[Aa]nnouncement)|app\.sharelinktechnologies\.com/widget/)",
                u,
            ):
                continue
            add(u, ids, "issuer", code, "issuer archive", parent_sha=r["sha256"])
            if code:
                for year in (2024, 2025, 2026):
                    try:
                        feed, account = weblink_archive_feed(b, u, year)
                    except (ValueError, UnicodeError):
                        continue
                    add(feed, ids, "weblink", code, account, str(year), r["sha256"])
    for code, ids in issuers.items():
        add(
            "https://www.marketindex.com.au/asx/" + code.lower() + "/announcements",
            ids,
            "listing",
            code,
            "public announcement catalogue",
        )
    for i, b in bindings.items():
        if reg[i].state == "北領地":
            for q in b["tenements"] + b["names"]:
                add(
                    "https://geoscience.nt.gov.au/gemis/simple-search?query=" + quote(q),
                    [i],
                    "geoscience",
                    title=q,
                )


if __name__ == "__main__":
    plan()
    save("plan", queue)
    acquire("published_reports", 21)
    expand()
    acquire("supplementary_indices")
