"""Cross-check related schedule lines against active permits, including wrapped licence lists."""

import re
from concurrent.futures import ThreadPoolExecutor
from geo_boundaries import with_query, get
from geo_fetch import base, read, save
from geo_register import titlelist
from geo_scope import aliases
import inputs as z


def related_queries(scopes):
    extra = read(base / "sa-boundaries.json") | {"QLD": read(base / "boundaries.json")["QLD"]}
    for key, row in extra.items():
        region = key.split("_")[0]
        titles = {
            t for x in scopes.values() if x["region"] == region for a in [x, *x["schedules"]] for t in a["titles"]
        }
        if key == "QLD":
            nums = sorted(t[3:] for t in titles if t.startswith("EPM"))
            yield key, with_query(row["requested_url"], where="permitnumber IN (" + ",".join(nums) + ")")
        else:
            prefix = key[3:]
            refs = [f"'{prefix} {v[len(prefix) :]}'" for v in sorted(titles) if re.match(r"^" + prefix + r"\d", v)]
            yield key, with_query(row["requested_url"], CQL_FILTER="tenement_label IN (" + ",".join(refs) + ")")


def full_lists(p, x):
    if x["region"] not in ("NT", "SA", "QLD") or not x["titles"]:
        return []
    groups = []
    for row in x["schedules"]:
        if not set(row["titles"]) - set(x["titles"]):
            continue
        text = " ".join(z.survey.pages(row["sha256"])[row["page"] - 1].split())
        start = text.index(row["quote"])
        text = text[start : start + len(row["quote"]) + 160]
        title = r"(?:EL|EPM|ML|MC|MPL)\s*\d+"
        for alias in aliases(p):
            regex = (
                r"(?<!\w)"
                + re.escape(alias)
                + r"\s*(?:tenements?\s*|[-–:]\s*)("
                + title
                + r"(?:(?:,\s*(?:and\s*)?|\s+(?:and|&)\s+)"
                + title
                + r")+)"
            )
            for match in re.finditer(regex, text, re.I):
                ids = titlelist(match[1])
                if len(ids) > 1:
                    groups.append(dict(row, quote=match[0], titles=ids, scope_marker=alias))
    return groups


def close_scopes():
    scopes = read(base / "title-groups.json")
    for p, x in scopes.items():
        proposals = full_lists(p, x)
        if not proposals:
            continue
        for a in proposals:
            known = {
                t for w in proposals if (w["sha256"], w["page"]) == (a["sha256"], a["page"]) for t in w["titles"]
            }
            if not set(x["titles"]) < known:
                continue
            x["original_titles"] = x["titles"]
            x["titles"] = sorted(known)
            x["linked"] = {}
            for row in proposals:
                if (row["sha256"], row["page"]) != (a["sha256"], a["page"]):
                    continue
                ed = next(
                    x
                    for x in z.survey.editions[row["sha256"]]
                    if p in x["project_ids"] and x["temporal_decision"]["status"] == "ELIGIBLE"
                )
                for t in row["titles"]:
                    x["linked"][t] = dict(
                        row,
                        url=ed["url"],
                        receipt_sha256=ed["receipt_sha256"],
                        temporal_decision=ed["temporal_decision"],
                    )
            break
    save("verified-groups.json", scopes)
    return scopes


if __name__ == "__main__":
    scopes = close_scopes()
    with ThreadPoolExecutor(max_workers=2) as pool:
        save("related.json", dict(pool.map(get, related_queries(scopes))))
