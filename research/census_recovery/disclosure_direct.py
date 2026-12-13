"""Read links declared in issuer preview frames and public authority catalogues."""

from disclosure_embedded import *
from au_ree_v3.issuer_publication import IssuerFrames


def direct():
    for r in sorted(routes.values(), key=lambda x: (not x["refs"], x["instant"], x["url"])):
        if r["role"] not in ("authority_record", "viewer") or not r.get("sha256"):
            continue
        b = retain(r["sha256"])
        if r["role"] == "viewer":
            frames = IssuerFrames()
            frames.feed(b.decode("utf-8", "replace"))
            for url in frames.sources:
                if re.fullmatch("https://app.sharelinktechnologies.com/announcement/asx/[a-f0-9]+", url):
                    add(
                        url,
                        r["projects"],
                        "pdf",
                        r["code"],
                        r["title"],
                        r["instant"],
                        r["sha256"],
                        next(iter(r["refs"]), ""),
                    )
        if r["role"] == "authority_record":
            title = r["title"].upper().replace(" ", "")
            for href, text in html_anchors(b, r["final"], "a[href]"):
                if "bitstream" not in href or not re.search("(?i)pdf|report", text):
                    continue
                url = urljoin(r["final"], href)
                targets = [
                    i
                    for i in r["projects"]
                    if not bindings[i]["tenements"]
                    or any(
                        re.search(
                            r"(?<!\d)" + re.escape(re.sub(r"^[A-Z]+", "", x.replace(" ", ""))) + r"(?!\d)", title
                        )
                        for x in bindings[i]["tenements"]
                    )
                ]
                if targets and prior.get(url, {}).get("status") != "PUBLIC_CAPTURED":
                    add(url, targets, "pdf", r["code"], text, "", r["sha256"])


if __name__ == "__main__":
    import disclosure_intake as feed
    import time

    early = S / "early"
    if "--viewers" in sys.argv:
        direct()
        for u in list(queue):
            if "app.sharelinktechnologies.com" != urlsplit(u).hostname:
                del queue[u]
        early.mkdir(exist_ok=True)
        feed.S = early
        if (early / "routes.json").exists():
            known = read(early / "routes.json")
            routes.update(known)
            for u in known:
                queue.pop(u, None)
            for e in read(early / "editions.json", []):
                if e not in editions:
                    editions.append(e)
    else:
        if early.exists():
            while not (early / "finished").exists():
                time.sleep(3)
            for u, r in read(early / "routes.json", {}).items():
                if u not in routes:
                    routes[u] = r
            for e in read(early / "editions.json", []):
                if e not in editions:
                    editions.append(e)
            save("routes", routes)
            save("editions", editions)
        direct()
    save("downloads", queue)
    print(Counter(urlsplit(u).hostname for u in queue), flush=True)
    acquire("linked_public_pdfs", 25)
    if "--viewers" in sys.argv:
        (early / "finished").touch()
