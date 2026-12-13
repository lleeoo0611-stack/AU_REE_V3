"""Official polygon requests and registries for the current list of title owners."""

import re
from urllib.parse import urlencode, urlsplit, parse_qsl
from concurrent.futures import ThreadPoolExecutor
import inputs as z
from geo_fetch import base, read, save, get


def with_query(url, **changes):
    fields = dict(parse_qsl(urlsplit(url).query))
    fields.update(changes)
    return url.split("?")[0] + "?" + urlencode(fields)


def requests():
    states = read(base / "states.json")
    vic = next(x for x in read(base / "government.json")["layers"] if x["layer"] == "VIC")
    nsw = states["NSW_METINDEX"]["final_url"]
    titles = {
        a: sorted(
            {
                int(t)
                for p, c in z.keys("geo")
                if z.registry[p].state == a
                for e in z.pr[p]["cells"]["tenements"]["entries"]
                for t in re.findall(r"\b[A-Z]+\s*([0-9]+)", e["value"])
            }
        )
        for a in ("新南威爾斯州", "維多利亞州")
    }
    vic_where = " OR ".join(f"tno LIKE '%{a}'" for a in titles["維多利亞州"])
    nsw_where = "title_no IN (" + ",".join(f"'{a}'" for a in titles["新南威爾斯州"]) + ")"
    return {
        "QLD": with_query(states["QLD"]["requested_url"], returnGeometry="true", outSR="4326"),
        "VIC": with_query(vic["query_url"], CQL_FILTER=vic_where),
        "NSW": with_query(
            nsw, typeNames="mining-and-exploration:titles_title_granted", CQL_FILTER=nsw_where, srsName="EPSG:7844"
        ),
        "SA": states["sarig-capabilities"]["requested_url"].replace(
            "mines_and_mineral_deposits", "mineral_tenements"
        ),
    }


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = dict(pool.map(get, requests().items()))
    rows["NT"] = read(base / "states.json")["NT_TITLES"]
    save("boundaries.json", rows)


def sa_sources():
    import re
    from geo_fetch import store

    response = read(base / "boundaries.json")["SA"]
    raw = store.read(response["sha256"]).decode()
    allowed = (
        "mineral_and_or_opal_exploration_licence",
        "mineral_claims",
        "mineral_leases",
        "miscellaneous_purposes_leases",
    )
    return {
        name.split(":")[-1]: with_query(
            response["requested_url"],
            request="GetFeature",
            typeName=name,
            outputFormat="application/json",
            maxFeatures=1,
            srsName="EPSG:7844",
        )
        for name in re.findall(r"<(?:wfs:)?Name>(.+?)</", raw)
        if name.split(":")[-1] in allowed
    }


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=2) as pool:
        save("sa-fields.json", dict(pool.map(get, sa_sources().items())))


def sa_requests():
    from geo_fetch import store
    import json

    titles = {
        t
        for p, c in z.keys("geo")
        if z.registry[p].state == "南澳大利亞州"
        for e in z.pr[p]["cells"]["tenements"]["entries"]
        for t in re.findall(r"([A-Z]+)\s*(\d+)", e["value"])
    }
    for name, rec in read(base / "sa-fields.json").items():
        if not rec.get("sha256"):
            continue
        sample = json.loads(store.read(rec["sha256"]))["features"][0]["properties"]
        ids = [f"'{prefix} {n}'" for prefix, n in sorted(titles) if prefix == sample["tenement_type"]]
        if ids:
            yield (
                "SA_" + sample["tenement_type"],
                with_query(
                    rec["requested_url"], CQL_FILTER="tenement_label IN (" + ",".join(ids) + ")", maxFeatures=100
                ),
            )


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=2) as pool:
        save("sa-boundaries.json", dict(pool.map(get, sa_requests())))
