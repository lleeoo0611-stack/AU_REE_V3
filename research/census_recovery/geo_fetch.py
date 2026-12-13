"""Refresh government layers, registrations and geometry separately from site matching."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
import time
from urllib.parse import parse_qsl, urlsplit, urlencode
from au_ree_v3.sources import ContentStore, fetch_public, public_response_record
from au_ree_v3.census_government_requery import acquire_requeries

base = Path(os.environ["W"]) / "geo"
before = Path(os.environ["R"]) / "geo"
store = ContentStore(base / "cas")


def get(item):
    name, url = item
    event = public_response_record(fetch_public(url, "GET", 55, 50000000, allow_redirects=False), store)
    print(name, event["status"], event.get("bytes"), flush=True)
    return name, dict(requested_url=url, **event)


def routes():
    if (base / "acquisition-inputs.json").exists():
        return read(base / "acquisition-inputs.json")["routes"]
    return json.load(gzip.open(Path(os.environ["D"]) / "final-a/census_field_binding_loop.json.gz"))[
        "government_requery"
    ]["baseline_routes"]


def read(path):
    return json.loads(path.read_bytes())


def save(name, obj):
    (base / name).write_text(json.dumps(obj, ensure_ascii=False))


def fetch():
    started = time.monotonic()
    cutoff = json.load(gzip.open(Path(os.environ["W"]) / "base/census_candidate_r342.json.gz"))["cutoff"]
    if (base / "acquisition-inputs.json").exists():
        state = read(base / "acquisition-inputs.json")["states"]
    else:
        state = {n: v["requested_url"] for n, v in read(before / "states.json").items()}
        for n, v in enumerate(read(before / "wa-query.json")):
            if "final_url" not in v:
                continue
            url = v["final_url"]
            args = dict(parse_qsl(urlsplit(url).query), returnGeometry="true", outSR="4326")
            state["WA_TITLES_" + str(n)] = url.split("?")[0] + "?" + urlencode(args)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = pool.map(get, state.items())
        government, digest = acquire_requeries(routes(), cutoff, store)
        save("government.json", government)
        print("Government", digest, flush=True)
        save("states.json", dict(responses))
    save("acquisition.json", {"government_receipt": digest, "seconds": time.monotonic() - started})


if __name__ == "__main__":
    fetch()
