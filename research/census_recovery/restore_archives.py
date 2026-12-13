"""Reuse URLs from archived recovery plans as leads, never their old policy or evidence."""

from restore_intake import p, z, cas, obtain, refs
from restore_links import extract
from au_ree_v3.sources import is_public_https_url


def archive():
    routes = {}
    keys = {i["project_id"] for i in refs}
    for f in ("resource_source_exact_recovery_v1", "source_edition_recovery_v1"):
        for case in z.read("config/research_profiles/_retired/" + f + ".json")["cases"]:
            i = case["project_id"]
            if i not in keys:
                continue
            for v in case["routes"]:
                u = v["url"]
                if not is_public_https_url(u):
                    continue
                r = routes.setdefault(u, dict(url=u, role="archived_link", project_ids=[]))
                shared = {h for x in refs if x["project_id"] == i for h in x["missing_sha256"]}
                r["project_ids"] = sorted(
                    {x["project_id"] for x in refs if shared.intersection(x["missing_sha256"])}
                )
    obtain(list(routes.values()))
    discovered = {}
    for r in z.read(p / "routes.json").values():
        if r["role"] == "archived_link" and r["status"] == "FETCHED" and "html" in (r["response_mime"] or ""):
            for link in extract(r):
                discovered[link["url"]] = link
    obtain(list(discovered.values()))


if __name__ == "__main__":
    archive()
