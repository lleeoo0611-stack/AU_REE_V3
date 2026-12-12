"""Reconstruct scoped resource-table inventories and admit reconciled original cells."""

from collections import defaultdict
from gzip import decompress
import json
import re

from .census_display_evidence import display_temporal
from .census_display_standard import entry
from .census_rule_trial import check_native_resource_triplet
from .issuer_status import index_scope_aliases
from .researcher_resource_rules import CUTOFF, LABEL, OCR_LABELLED, SCOPE, publication_bound, scope_receipt
from .resource_column_map import resource_tables

_RESOURCE = re.compile(r"\b(?:MRE|Mineral Resources?|Resource (?:estimate|summary|statement))\b", re.I)
_NOT_RESOURCE = re.compile(
    r"\b(?:reserves?|targets?|inventory|exploration results|drilling|metallurg\w*|production|assays?)\b", re.I
)


def original_inventory(survey, editions, ocr, packet, parent, policy_sha, preview=None):
    """Re-read native bytes and the matched OCR view; record alternate reconciliation."""
    import pymupdf

    payload = json.loads(decompress(survey.cas.read(packet)))
    if payload["parent"] != parent or payload["policy_sha256"] != policy_sha:
        raise ValueError("OCR packet belongs to a different source checkpoint or reading policy")
    if len({(s, p) for s, p, _ in payload["pages"]}) != len(payload["pages"]):
        raise ValueError("Duplicate OCR page in positioned evidence")
    by_sha = defaultdict(list)
    for sha, page, words in payload["pages"]:
        by_sha[sha].append((page, words))
    inventory, documents, failures = {}, {}, []
    for sha in sorted({e["sha256"] for group in editions.values() for e in group if e["kind"] == "pdf"}):
        pages = survey.pages(sha)
        if not pages:
            continue
        raster = sorted(
            set(ocr.image_pages(sha, tuple(pages), ("",))) | {i for i, t in enumerate(pages, 1) if not t.strip()}
        )
        unread = [i for i in raster if not ocr.read(sha, i).strip()]
        with pymupdf.open(stream=survey.cas.read(sha), filetype="pdf") as pdf:
            if len(pdf) != len(pages):
                raise ValueError("Page count differs between PDF readers")
            native = list(
                resource_tables(sha, ((i + 1, [w[:5] for w in p.get_text("words")]) for i, p in enumerate(pdf)))
            )
        if preview:
            retries = {t["page"] for t in native if t["reconciliation"]["status"]=="FAIL"}
            for page in sorted(retries - {p for p,_ in by_sha[sha]}):
                result = preview.positioned(sha,page)
                words = [[*w.bbox,w.text,str(w.confidence)] for w in result.words] if result else []
                by_sha[sha].append((page,words))
        image = list(resource_tables(sha, sorted(by_sha[sha]), "ocr"))
        inventory[sha] = native + image
        documents[sha] = {
            "sha256": sha,
            "pages": len(pages),
            "image_pages": raster,
            "unreadable": unread,
            "methods": ["text_layer", "ocr", "table_structure"],
            "positioned_pages": len(by_sha[sha]),
            "all_pages_read": not unread,
            "table_count": len(native) + len(image),
        }
        for table in native + image:
            if table["reconciliation"]["status"] != "FAIL":
                continue
            if table in native and table["page"] not in {p for p, _ in by_sha[sha]}:
                raise ValueError(f"Missing independent OCR retry for {table['table_id']}")
            opposite = image if table in native else native
            attempts = [t for t in opposite if t["page"] == table["page"]]
            failures.append(
                {
                    "table_id": table["table_id"],
                    "title": table["title"],
                    "check": table["reconciliation"],
                    "retry": "ocr" if table in native else "native",
                    "alternate_tables": {t["table_id"]: t["reconciliation"]["status"] for t in attempts},
                }
            )
    return inventory, documents, failures


def _category(cell, classes):
    category = cell["classification"]
    if category == "inferred":
        return "inf"
    if category == "mi" or category == "indicated" and not classes.intersection({"measured", "mi"}):
        return "mi"
    return ""


def _triplet(table, row, prefix):
    measures = {}
    for item in row:
        fields = {
            "raw_value": item["value"],
            "raw_unit": item["unit"],
            "native_precision": item["value"],
            "category": prefix,
            "statement_id": table["table_id"],
            "scope": table["title"],
            "material": "ore",
            "basis": "ORE" if item["role"] == "ore_mt" else "TREO",
        }
        measures[prefix + "_" + item["role"]] = {"fields": fields, "proof": {"locator": str(item["bbox"])}}
    record = {
        "statement_id": table["table_id"],
        "category": prefix,
        "scope": table["title"],
        "measurements": measures,
    }
    return check_native_resource_triplet(record, prefix + "_ore_mt")


def table_facts(table):
    """Retain qualifiers and apply the existing three-operand test to each physical row."""
    grouped = defaultdict(list)
    for item in table["cells"]:
        grouped[item["page"], item["line"]].append(item)
    classes = {x["classification"] for x in table["cells"]}
    for row in grouped.values():
        prefix = _category(row[0], classes)
        if prefix:
            check = _triplet(table, row, prefix)
            for c in row:
                if c["role"] in {"ore_mt", "treo_grade", "treo_kt"} and check["status"] == "PASS":
                    yield prefix + "_" + c["role"], c, check
        if row[0]["classification"] == "total":
            for c in row:
                if (c["role"].startswith("el_") or c["role"] in {"ndpr", "hree_dytb"}) and c["unit"] in {
                    "ppm",
                    "%",
                }:
                    yield c["role"], c, table["reconciliation"]


def _aligned(anchor, table):
    proof = anchor["evidence"]
    if (proof.get("sha256"), proof.get("page")) != (table["sha256"], table["page"]):
        return False
    titles = re.findall(r"\btable\s+([\dA-Za-z-]+)", anchor["value"], re.I)
    if titles:
        return bool(re.search(r"\btable\s+" + re.escape(titles[0]) + r"\b", table["title"], re.I))
    return _RESOURCE.search(table["title"]) is not None


def _describe(t, anchors, reg, clock):
    title = t["title"]
    exact = any(_aligned(a, t) for a in anchors)
    named = any(
        re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", title, re.I) for alias in index_scope_aliases(reg)
    )
    total = bool(scope_receipt([{"quote": title}]))
    classes = sorted({c["classification"] for c in t["cells"] if c["classification"]})
    reason = ""
    if _NOT_RESOURCE.search(title) or not (_RESOURCE.search(title) or exact):
        reason = "RESOURCE_STATEMENT_UNBOUND"
    elif not exact and (anchors or not named or not total):
        reason = "PROJECT_SCOPE_UNBOUND"
    elif not clock:
        reason = "PUBLICATION_DATE_UNBOUND"
    elif t["sensitivity"] and not (t["cutoff"] and re.search(r"\breported at\b", title, re.I)):
        reason = "UNSUPPORTED_CUTOFF_BASIS"
    elif not set(classes).intersection({"inferred", "mi", "measured", "indicated"}):
        reason = "JORC_CLASSIFICATION_UNBOUND"
    elif t["ambiguous"] or t["reconciliation"]["status"] != "PASS":
        reason = "COLUMN_ROLE"
    return {
        "table_id": t["table_id"],
        "page": t["page"],
        "sha256": t["sha256"],
        "title": title,
        "classes": classes,
        "publication": clock.get("publication_sort_day"),
        "date_role": "publication_upper_bound" if not clock.get("published_at") else "publication",
        "scope": "project_total" if total else "selected_scope" if exact else "unbound_or_deposit",
        "cutoff": t["cutoff"],
        "sensitivity": t["sensitivity"],
        "blocking_reason": reason,
        "restated": bool(re.search(r"unchanged|previously reported|restat", title, re.I)),
    }


def select_table(project, reg, scope, inventory, qualified, cutoff, fields):
    anchors = project["cells"]["mre_scope"]["entries"]
    choices, review = {}, []
    for sha, edition in sorted(scope.items()):
        clock = publication_bound(display_temporal(qualified, edition), cutoff)
        for t in inventory.get(sha, ()):
            rec = _describe(t, anchors, reg, clock)
            rec["potential_fields"] = sorted({f for f, _, _ in table_facts(t) if f in fields})
            rec["potential_count"] = len(rec["potential_fields"])
            rec["scope_text"] = t["title"]
            rec["estimate_dates"] = re.findall(r"\b(?:19|20)\d{2}\b", t["title"])
            review.append(rec)
            if rec["blocking_reason"]:
                continue
            score = (
                rec["scope"] == "project_total",
                rec["publication"],
                bool(rec["cutoff"]),
                not rec["restated"],
                t["method"] == "native",
            )
            choices[t["table_id"]] = (score, t, clock)
    best = max((v[0] for v in choices.values()), default=None)
    tied = [v for v in choices.values() if v[0] == best]
    result = {"tables": review, "tied": [t["table_id"] for _, t, _ in tied], "selected": None}
    if len(tied) != 1:
        return result, None, {}
    _, t, clock = tied[0]
    result["selected"] = t["table_id"]
    return result, t, clock


def table_options(table, clock, edition, fields, preview):
    """Emit only one coherent statement. Reject other materials and unbound reporting bases."""
    if re.search(r"concentrate|% of|distribution|basket|heavy mineral|%\s*HM", " ".join(table["context"]), re.I):
        return
    facts = list(table_facts(table))
    for f, c, check in facts:
        if f not in fields or not c["unit"]:
            continue
        if sum(field == f for field, _, _ in facts) != 1:
            continue
        rule = OCR_LABELLED if table["method"] == "ocr" else LABEL
        metadata = {
            "table_id": table["table_id"],
            "column_binding": c,
            "category_check": table["reconciliation"],
            "value_check": check,
            "temporal_decision_id": clock["temporal_decision_id"],
        }
        grade = "VERIFIED"
        if rule == OCR_LABELLED:
            crop = preview.crop_hash(table["sha256"], c["page"], tuple(c["bbox"]))
            if not crop or not c.get("confidence"):
                continue
            metadata.update(crop_sha256=crop, ocr_confidence=c["confidence"])
            grade = "OCR_UNCHECKED"
        proof = {
            "sha256": table["sha256"],
            "url": edition["url"],
            "page": c["page"],
            "quote": c["quote"],
            "locator": f"PDF page {c['page']}, row {c['line']}, {c['column_label']}",
            "metadata": metadata,
            **clock,
        }
        value = c.get("reported_as") or f"{c['value']} {c['unit']}"
        out = entry(
            value,
            "AS_REPORTED_RESOURCE",
            proof,
            statement_id=table["table_id"],
            scope=table["title"],
            raw_value=c["value"],
            raw_unit=c["unit"],
            unit=c["unit"],
            category=c["classification"],
            basis=c["column_label"],
            badges=[grade],
            reported_as=c.get("reported_as"),
        )
        yield f, {
            **proof,
            "entry": out,
            "rule_id": rule,
            "eligible_rule_set": [SCOPE],
            "blocking_reason": "",
            "candidate_value": value,
            "evidence_grade": grade,
            "read_method": [table["method"], "table_structure"],
        }
    if "mre_cutoff" in fields and (threshold := table["cutoff"]) and table["method"] == "native":
        quote = threshold["cutoff_witness"]["quote"]
        proof = {
            "sha256": table["sha256"],
            "url": edition["url"],
            "page": table["page"],
            "quote": quote,
            "locator": table["table_id"],
            "metadata": {"table_id": table["table_id"], "category_check": table["reconciliation"]},
            **clock,
        }
        out = entry(
            threshold["value"],
            "AS_REPORTED_RESOURCE",
            proof,
            statement_id=table["table_id"],
            basis=threshold["cutoff_basis"],
            scope=table["title"],
        )
        yield "mre_cutoff", {
            **proof,
            "entry": out,
            "rule_id": CUTOFF,
            "blocking_reason": "",
            "candidate_value": threshold["value"],
        }
