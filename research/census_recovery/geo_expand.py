"""Resolve complete current schedules and compare official title polygons to competing sites."""

import re
from collections import defaultdict
import inputs as z
from geo_fetch import base, read, save, get, before
from geo_boundaries import with_query


def group_schedules(record):
    if record["region"] not in ("NT", "VIC"):
        return []
    groups = defaultdict(list)
    for row in record["schedules"]:
        if len(row["titles"]) == 1 and re.search(r"\bCurrent\s+(?:\d+\.?\d*\s+)?\d+/\d+/\d{4}", row["quote"]):
            groups[row["sha256"], row["page"]].append(row)
    found = [v for v in groups.values() if set(record["titles"]) <= {a["titles"][0] for a in v}]
    if not record["titles"] or len({tuple(sorted(a["titles"][0] for a in v)) for v in found}) != 1:
        return []
    return sorted(found, key=lambda group: (group[0]["sha256"], group[0]["page"]))[0]


def expand():
    links = read(base / "scope.json")
    for p, record in links.items():
        schedule = group_schedules(record)
        if not schedule or not set(record["titles"]) < {a["titles"][0] for a in schedule}:
            continue
        record["original_titles"] = record["titles"]
        record["titles"] = sorted({a["titles"][0] for a in schedule})
        record["linked"] = {}
        for row in schedule:
            ed = next(
                x
                for x in z.survey.editions[row["sha256"]]
                if p in x["project_ids"] and x["temporal_decision"]["status"] == "ELIGIBLE"
            )
            record["linked"][row["titles"][0]] = dict(
                row, url=ed["url"], receipt_sha256=ed["receipt_sha256"], temporal_decision=ed["temporal_decision"]
            )
    save("title-groups.json", links)
    return links


def query(scopes):
    state = read(base / "states.json")
    urls = {}
    initial = (
        set(read(base / "acquisition-inputs.json")["wa_titles"])
        if (base / "acquisition-inputs.json").exists()
        else {t for rec in read(before / "dispositions.json") for t in rec.get("wa_title_status", {})}
    )
    wa = sorted(
        {t for x in scopes.values() if x["region"] == "WA" for a in [x, *x["schedules"]] for t in a["titles"]}
        - initial
    )
    for i in range(0, len(wa), 24):
        query = "fmt_tenid IN (" + ",".join("'" + t + "'" for t in wa[i : i + 24]) + ")"
        urls["WA_TITLES_ADD_" + str(i)] = with_query(state["WA_TITLES_0"]["requested_url"], where=query)
    vic = sorted({re.sub("[A-Z]", "", t) for x in scopes.values() if x["region"] == "VIC" for t in x["titles"]})
    urls["VIC"] = with_query(
        read(base / "boundaries.json")["VIC"]["requested_url"],
        CQL_FILTER=" OR ".join(f"tno LIKE '%{t}'" for t in vic),
    )
    save("expanded.json", dict(get(pair) for pair in urls.items()))


if __name__ == "__main__":
    query(expand())
