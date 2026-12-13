from oxide_intake import *
from au_ree_v3.issuer_publication import parse_archive_index
from au_ree_v3.census_discovery import child_links
from urllib.parse import unquote

labels = {}
chosen = {}
budget = 340 * 1024 * 1024
vol = sum(v.get("size", 0) for v in routes.values())


def collect(r, u, title, instant=""):
    code = r["code"]
    ps = (set(r["projects"]) | issuers.get(code, set())) & set(P)
    if not ps or u in known or u in blocked or u in routes:
        return
    if instant and instant[:10] > cutoff:
        return
    text = unquote(title or "").strip()
    if re.search(r"Annual General|quarterly|Appendix [235]|notice of", text, re.I):
        return
    strength = 0
    for pid in sorted(ps):
        keys = [x for x in index_scope_aliases(reg[pid]) if len(x) >= 3]
        named = any(re.search(r"\b" + re.escape(x) + r"\b", text, re.I) for x in keys)
        if code == "ALK" and not (named or re.search(r"dubbo|DZP|Toongi|Zirconia", text, re.I)):
            continue
        match = 8 * bool(
            re.search(
                r"\bMRE\b|(?:mineral|rare earth).?resource|jorc|maiden resource|resource (?:estimate|upgrade|update)|REE (?:distribution|basket)|oxide.distribution",
                text,
                re.I,
            )
        )
        grade = 4 * bool(
            re.search(
                r"pre.?(?:feasibility|study)|scoping study|feasibility study|rare.earth|NdPr|\bREE\b", text, re.I
            )
        )
        if named:
            grade += 2
        if code == "ALK":
            grade += 5
        strength = max(strength, match + grade)
    if strength < 5:
        return
    labels[u] = dict(
        headline=text, date=instant, code=code, parent=r["sha256"], projects=sorted(ps), priority=strength
    )


for u, r in {**known, **routes}.items():
    if not r.get("sha256") or not set(r.get("projects", [])) & set(P) and r.get("code") not in issuers:
        continue
    if r["role"] not in ("archive", "exchange", "issuer") or r["status"] != "FETCHED":
        continue
    k = r["sha256"]
    src = C if C.path(k).exists() else held(k)
    if not src:
        continue
    try:
        raw = src.read(k)
        if r["role"] == "archive":
            for item in parse_archive_index(raw, r["code"], int(u[-4:])):
                ident = item["document_id"]
                if any(ident in key for key in (*known, *blocked, *routes)):
                    continue
                collect(
                    r,
                    f"https://wcsecure.weblink.com.au/pdf/{r['code']}/{ident}.pdf",
                    item["headline"],
                    item["archive_day"],
                )
        elif "/wp-json/" in u:
            for item in json.loads(raw):
                if item.get("mime_type") == "application/pdf":
                    collect(r, item["source_url"], item["title"]["rendered"], item["date"])
        elif r["role"] == "exchange" or "sitemap" not in u:
            for link, role, title, instant in child_links(r, raw, re.compile(".*")):
                if role == "pdf":
                    collect(r, link, title, instant)
    except (KeyError, TypeError, AttributeError, ValueError):
        continue
save("leads", labels)
sortedlabels = sorted(labels.items(), key=lambda r: (r[1]["priority"], r[1]["date"]), reverse=True)


def byname(item):
    u, r = item
    return (sum(t["code"] == r["code"] for t in chosen.values()), -r["priority"], r["date"])


print("leads", len(labels), collections.Counter(t["code"] for t in labels.values()), flush=True)
if __name__ == "__main__":
    while sortedlabels:
        sortedlabels.sort(key=byname)
        u, r = sortedlabels.pop(0)
        chosen[u] = r
        if not C.path(r["parent"]).exists():
            retain(r["parent"])
        add(u, r["projects"], "pdf", r["code"], r["headline"], r["date"], r["parent"])
        vol = sum(t.get("size", 0) for t in routes.values())
        if vol > budget:
            break
        if len(queue) == 4 or not sortedlabels:
            acquire("resource_announcement", 17)
