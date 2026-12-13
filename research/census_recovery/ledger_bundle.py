"""Preserve intake metadata and reproducible per-purpose ledgers, excluding all original files."""

from pathlib import Path
import hashlib, json, os, re, sys
from collections import Counter
import inputs as z
from projection import LANES, base, group, get, cut
from au_ree_v3.census_display_exports import digest

EXCLUDED = {"plan.json", "anchors.json.gz", "initial.json.gz", "sa-fields.json", "reading_key.json"}


def data_files():
    for lane in LANES:
        for path in sorted((z.W / lane).glob("*.json*")):
            if path.suffix not in (".json", ".gz") or path.name in EXCLUDED:
                continue
            yield str(path.relative_to(z.W)), path
    for name in ("A.json", "B.json", "C.json", "eligible.json.gz", "lost.json"):
        yield "base/" + name, z.base / name
    yield "output/source_register.json", z.W / "output/source_register.json"


def idmap():
    remote = "bb5381669c1debd8173bea132dc2b9a1e0f5fcc2"
    files = {}
    for nm, p in data_files():
        v = z.read(p)
        if re.search(
            r"(?i)[?&](?:access_token|signature|api[_-]?key|password|X-Amz-Signature|auth|token)=", json.dumps(v)
        ):
            raise ValueError(nm, "private URL")
        files[nm] = v
    manifest = {}
    for lane in LANES:
        root = z.W / lane / "cas"
        manifest[lane] = sorted(
            f.name for f in (root / "objects").glob("*") if re.fullmatch("[0-9a-f]{64}", f.name)
        )
    other = z.D / "final-a/census_field_binding_loop.json.gz"
    historical = z.store.put(other.read_bytes()) if other.is_file() else os.environ["HISTORICAL_BINDING"]
    pack = dict(
        files=files,
        cas_objects=manifest,
        parent=remote,
        historical_binding=historical,
        version="census-recovery-inputs-v1",
    )
    return pack


def report_policy(disp, details):
    blocked = [k for k, v in disp.items() if v["category"] == "RULE_LIMIT"]
    examples = [
        dict(e["evidence"], project_id=e["project_id"])
        for e in details
        if e["lane"] == "descriptive" and e.get("column_id") == "deposit_type"
    ]
    for k in blocked:
        if k[1] == "deposit_type" and len(examples) < 3:
            c = disp[k]["evidence"].get("prior_quote")
            if c and c.get("quote"):
                examples.append(dict(c, project_id=k[0]))
    controls = get("oxide", "policies.json", [])
    controls.append(
        dict(
            keys=[k for k in blocked if k[1] == "deposit_type"],
            examples=examples[:3],
            policy="F-6 / F-19",
            policy_options=[
                dict(option="維持受控分類，保留逐字描述與未核准的詞彙命中。", effect=0),
                dict(
                    option="另授權逐字賦存描述欄，僅可採本案正面敘述。23 格是受影響上限，需再排除聯想與比較。",
                    potential_direct=len(
                        {
                            e["project_id"]
                            for e in details
                            if e["lane"] == "descriptive" and e.get("column_id") == "deposit_type"
                        }
                    ),
                ),
            ],
        )
    )
    return controls
