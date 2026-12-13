"""Fill display-only rows, preserving the original statement key of every calculation."""

from oxide_recovery import *
from oxide_distribution import chart_facts
from oxide_ore import sums
from oxide_historical import historical_facts
from oxide_exclusions import conflicting_entries, products, elsewhere
from au_ree_v3.census_recalculation import GROUPS, recalculate, resolved_calculation
from au_ree_v3.census_display_statement_context import oxide_disclosure_counts
from au_ree_v3.census_display_recovery import select_readback_items
from au_ree_v3.census_binding_resources import OXIDE_GROUPS
from au_ree_v3.observations import digest
from copy import deepcopy
from hashlib import sha256


def lineage(record):
    e = record["evidence"]
    m = e["metadata"]
    record["lineage_id"] = digest(
        [record["statement_id"], e["sha256"], e["locator"], record["basis"], record["raw_value"], record["unit"]]
    )
    if record["origin"] == "DISPLAY_DERIVATION":
        record["input_ids"] = []
        for o in m["operands"]:
            source = o["evidence"]
            oid = digest(
                [
                    record["statement_id"],
                    source["sha256"],
                    source["locator"],
                    o["species"],
                    o["value"],
                    "% of TREO" if record["material"] == "REPORTED_TREO" else o["unit"],
                ]
            )
            o["lineage_id"] = oid
            record["input_ids"].append(oid)
        m.update(rule=m["formula_id"], input_ids=record["input_ids"])
    return record


def run():
    begin = time.monotonic()
    scopes, q, s = inputs()
    read = z.read(out / "reread.json.gz")
    data = {}
    special = {}
    additional = list(products(scopes, s, q, read))
    conflicts = conflicting_entries(scopes, s)
    for x in z.anchors:
        for field in x["column_ids"]:
            key = x["project_id"], field
            if key in z.keys("oxide") and field.startswith("el_"):
                special[key] = elsewhere(x["project_id"], x["sha256"], field, x["page"], s)
    changes = []
    audit = {}
    for pid, needed in requested.items():
        pr = deepcopy(z.pr[pid])
        project = z.registry[pid]
        discovered = collections.defaultdict(list)
        context = pid, scopes[pid], s, q, cutoff

        def add(field, v, note):
            if (pid, field) in conflicts:
                return
            item = dict(project_id=pid, column_id=field, entry=lineage(v), note=note)
            if field in needed:
                discovered[field].append(item)
            else:
                additional.append(dict(kind="HISTORICAL_STATEMENT", **item))

        for h, e in scopes[pid].items():
            if h not in read["sources"] or not any(
                len(o["species"]) == 15 for o in read["sources"][h]["occurrences"]
            ):
                continue
            panel = dict(chart_facts(project, e, s, q, cutoff))
            if not panel:
                continue
            note = "原報較早估算，按圖表右側 TREO 分布而非左側經濟價值。獨立列示，不與其他估算混算。"
            for field, v in panel.items():
                add(field, v, note)
            for field, inputs_ in GROUPS.items():
                val, ev, detail = resolved_calculation(field, [panel[k] for k in inputs_], context)
                add(field, entry(val, "DISPLAY_DERIVATION", ev, **detail), note)
        for field, v in historical_facts(read["panels"][pid], project, scopes[pid], s, q, cutoff):
            add(
                field,
                v,
                "發行人歷史主礦床估算原報 ppm，表內未另註材料。表尾所示版本與截值獨立保留，不採相鄰延伸部位，不與後續版本混算。",
            )
        bypanel = collections.defaultdict(list)
        for f, rec in read["panels"][pid]:
            if (
                rec["basis"] in OXIDE_GROUPS["magnet_reo"]
                and rec["evidence"]["metadata"]["rule"] == "census-resource-attributes-as-rows-v1"
            ):
                bypanel[rec["statement_id"]].append(rec)
        for rows in bypanel.values():
            if set(x["basis"] for x in rows) != set(OXIDE_GROUPS["magnet_reo"]) or len(rows) != 4:
                continue
            for field, v in sums(pid, rows, context):
                add(
                    field,
                    v,
                    "同份估算的 Total or average 全礦石百分比。逐一覆核分級 ppm 原報、單一礦體塊模與乾體積密度。原報檔名可追，未取得私人資料室檔案。",
                )
        for field, cands in discovered.items():
            if len(cands) != 1:
                raise ValueError("Conflicting candidates require review")
            v = cands[0]["entry"]
            if v["origin"] == "AS_REPORTED_RESOURCE" and not select_readback_items(field, [v]):
                raise ValueError("Unselected native measurement")
            changes.append(cands[0])
            pr["cells"][field].update(status="PRESENT", entries=[v])
        for x in additional:
            if x["kind"] == "HISTORICAL_STATEMENT" and x["project_id"] == pid and x["column_id"] in fields:
                pr["cells"][x["column_id"]]["entries"].append(x["entry"])
        audit[pid] = {}
        list(recalculate(pr, scopes[pid], s, q, cutoff, audit[pid]))
        entries = {f: c["entries"] for f, c in pr["cells"].items()}
        audit[pid]["statement_counts"] = [
            dict(value=v, statement=extra["statement_id"], fields=a["metadata"]["element_fields"])
            for v, a, extra in oxide_disclosure_counts(entries)
        ]
    z.save(out / "gains.json", changes)
    z.save(out / "supplements.json", additional)
    z.save(
        out / "material.json.gz",
        dict(
            audit=audit,
            special=[dict(project_id=i, column_id=f, record=v) for (i, f), v in special.items()],
            conflicts=[dict(project_id=i, column_id=f, record=v) for (i, f), v in conflicts.items()],
            seconds=time.monotonic() - begin,
            peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        ),
    )
    print("gains", [(r["column_id"], r["entry"]["value"]) for r in changes], flush=True)
    print("supplements", len(additional), flush=True)


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        run()
