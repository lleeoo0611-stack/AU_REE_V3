"""Rebuild a pinned, ordered OCR word packet from an original CAS and page plan."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from au_ree_v3.census_rule_trial_run import MODEL
from au_ree_v3.region_ocr import load_region_ocr_policy, open_region_ocr
from au_ree_v3.sources import ContentStore


def recognize(store, plan, policy, model):
    for digest, page in plan:
        with open_region_ocr(store.read(digest), digest, model_path=model, policy=policy) as reader:
            result = reader.recognize(page)
        yield [digest, page, [[*w.bbox, w.text, str(w.confidence)] for w in result.words]]


def encode(plan, pages):
    body = {key: plan[key] for key in ("policy_sha256", "parent")}
    body["pages"] = list(pages)
    if [[s, p] for s, p, _ in body["pages"]] != plan["pages"]:
        raise ValueError("Page plan mismatch")
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    packet = gzip.compress(raw, compresslevel=5, mtime=0)
    if sha256(packet).hexdigest() != plan["packet_sha256"]:
        raise ValueError("OCR output drift. Keep the archived packet.")
    return packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--model", type=Path, default=MODEL)
    parser.add_argument("--policy", type=Path, default=Path("config/research_profiles/region_ocr_v1.json"))
    args = parser.parse_args()
    store = ContentStore(args.assets)
    plan = json.loads(gzip.decompress(args.plan.read_bytes()))
    for f, field in ((args.model, "model_sha256"), (args.policy, "policy_sha256")):
        if sha256(f.read_bytes()).hexdigest() != plan[field]:
            parser.error(f"Wrong {field}")
    policy = load_region_ocr_policy(args.policy)
    print(store.put(encode(plan, recognize(store, plan["pages"], policy, args.model))))


if __name__ == "__main__":
    main()
