"""Capture issuer contact pages as support for domains printed on scoped original PDFs."""

from collections import defaultdict
from datetime import date
from hashlib import sha256
import re
from types import SimpleNamespace
from urllib.parse import urlsplit
import inputs as z
from au_ree_v3.sources import ContentStore, public_responses, fetch_public, capture_edition, is_public_https_url
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_discovery import ZONE
from au_ree_v3.exchange_listing import canonical_issuer_name

root = z.W / "descriptive"


def contact_links(i, edition):
    code = z.registry[i].listing_code or ""
    key = canonical_issuer_name(z.registry[i].developer).split()[0].lower()
    for n, page in enumerate(z.survey.pages(edition["sha256"]), 1):
        for ix, line in enumerate(page.splitlines(), 1):
            for m in re.finditer(
                r"(?<![\w@])(?:https://|www\.)[.\w-]+\.(?:com(?:\.au)?|net(?:\.au)?)\b", line, re.I
            ):
                link = m.group()
                url = (link if "://" in link else "https://" + link).lower().rstrip("/") + "/"
                host = urlsplit(url).hostname
                if not is_public_https_url(url):
                    continue
                if not host.removeprefix("www.").startswith(key) and not (
                    code and code.lower() in host.split(".")
                ):
                    continue
                yield (
                    url,
                    dict(sha256=edition["sha256"], project_id=i, page=n, line=ix, quote=" ".join(line.split())),
                )


if __name__ == "__main__":
    C = ContentStore(root / "cas")
    prior = C.prior_captures()
    profile = SimpleNamespace(timezone=ZONE, research_cutoff=date.fromisoformat(z.board["cutoff"]))
    by = defaultdict(list)
    queue = {}
    with using_pdf_parse_cache(z.W / "views"):
        for i, f in z.keys("descriptive"):
            if f != "issuer_website":
                continue
            for e in z.editions:
                if i not in e["project_ids"]:
                    continue
                for u, anchor in contact_links(i, e):
                    task = queue.setdefault(u, dict(url=u, project_ids=[i], witnesses=[]))
                    if anchor not in task["witnesses"]:
                        task["witnesses"].append(anchor)
    blocked = z.read(z.R / "search/restrictions.json")
    rows = list(queue.values())
    captures = []
    for item, resp in zip(
        rows,
        public_responses(rows, "GET", 3, 13, 5 * 1024 * 1024, fetch_public, restricted_hosts=blocked),
        strict=True,
    ):
        u = item["url"]
        item.update(status=resp.status, http_status=resp.http_status, at=resp.at, final_url=resp.final_url)
        if resp.status == "FETCHED":
            sk = "issuer-contact-" + sha256(u.encode()).hexdigest()[:24]
            seed = dict(
                url=u,
                source_key=sk,
                source_keys=[sk],
                references=sorted({q["sha256"] for q in item["witnesses"]}),
                kind="html",
                historical_sha256=[],
                project_ids=item["project_ids"],
            )
            event, ed = capture_edition(seed, resp, C, profile, prior, by)
            item.update(status=event["status"], sha256=C.put(resp.payload))
            if ed:
                item["capture_sha256"] = ed["receipt_sha256"]
                captures.append(ed)
        print(u, item["status"], item.get("sha256", "")[:8], flush=True)
    z.save(root / "routes.json", rows)
    z.save(root / "editions.json", captures)
