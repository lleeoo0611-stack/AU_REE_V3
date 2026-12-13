"""Screen all project-bound sources, including prior witnesses excluded from fresh intake."""

import re, os
from collections import defaultdict
from functools import lru_cache
from au_ree_v3.contracts.temporal import TemporalDecision
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.documents import DocumentCache
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.observations import digest
import inputs as z

OUT = z.W / "mass"
TREO = re.compile(r"\b(?:TREO|TREO[+]Y|REO|total rare earth oxides?)\b", re.I)
CLASS = re.compile(r"\b(?:measured|indicated|inferred|M\+I|M&I)\b", re.I)
NOTE = re.compile(r"rounded|rounding|significant figures?|significant digits?|nearest (?:10|100)|correction", re.I)
CUTOFF = re.compile(r"cut[\s-]*off|pit shell", re.I)
FACT = re.compile(r"\b(?:\d+[.\d,]*\s*(?:Mt|t|ppm|%)|tonnes|category|classification|Mt\b)", re.I)
TECH = re.compile(r"\b(?:monazite|xenotime|Nb2O5|THM|HM|ilmenite|total heavy mineral)\b", re.I)
OUT.mkdir(exist_ok=True)


def norm(s):
    return " ".join(s.split())


def row(n, text):
    return {"line": n, "quote": norm(text)}


def sources(pid):
    return {
        e["sha256"]: e
        for e in z.editions
        if pid in e["project_ids"]
        and e["kind"] == "pdf"
        and e["temporal_decision"]["source_sha256"] == e["sha256"]
        and publication_bound(TemporalDecision(**e["temporal_decision"]), z.ev["cutoff"])
    }


def selected(pid):
    return {
        k: v["entries"][0]
        for k, v in z.pr[pid]["cells"].items()
        if k.startswith(("mre_", "mi_", "inf_")) and v["entries"]
    }


def proof(ed):
    return dict(
        sha256=ed["sha256"],
        url=ed["url"],
        receipt_sha256=ed["receipt_sha256"],
        temporal_decision_id=ed["temporal_decision"]["decision_id"],
    )


def ref(pid):
    return [
        x for x in z.anchors if x["project_id"] == pid and any((pid, f) in z.keys("mass") for f in x["column_ids"])
    ]


def historical(pid):
    return {t["evidence"]["sha256"]: t["evidence"] for t in selected(pid).values() if t["evidence"].get("sha256")}


def review_document(pid, h, pages):
    names = [a for a in index_scope_aliases(z.registry[pid]) if len(a) > 2]
    alias = re.compile("|".join(map(re.escape, names)) or r"(?!)", re.I)
    series = defaultdict(list)
    for page, text in enumerate(pages, 1):
        body = norm(text)
        if not body:
            series["no_native_text"].append(page)
            continue
        if alias.search(body):
            series["same_name"].append(page)
        if CUTOFF.search(body):
            series["cutoff"].append(page)
        if TECH.search(body) and CLASS.search(body):
            series["other_minerals_with_category"].append(page)
        if TREO.search(body):
            series["reo"].append(page)
            if CLASS.search(body) and FACT.search(body):
                series["class_and_reo"].append(page)
                lines = text.splitlines()
                for n, s in enumerate(lines, 1):
                    if NOTE.search(s) or TREO.search(s) or (CLASS.search(s) and re.search(r"\d", s)):
                        series["witness"].append(dict(page=page, **row(n, s)))
    return dict(sha256=h, pages=len(pages), **series)


def inventory():
    cache = DocumentCache()
    result = {}
    for pid in sorted({pid for pid, _ in z.keys("mass")}):
        current = sources(pid)
        extra = historical(pid)
        inspected = []
        for h in sorted(current.keys() | extra.keys()):
            desc = (
                proof(current[h])
                if h in current
                else dict(sha256=h, url=extra[h]["url"], use="historical cross-check only")
            )
            doc = z.survey.document(h) if h in current else cache.pdf(z.store.read(h), h)
            if not doc:
                inspected.append(dict(**desc, error="DOCUMENT_UNREADABLE"))
                continue
            inspected.append({**desc, **review_document(pid, h, doc.pages)})
        result[pid] = inspected
        z.save(OUT / "reading.json.gz", result)
    return result


def regional_inputs():
    return digest(
        sorted(
            (x["sha256"], x["receipt_sha256"])
            for x in z.editions
            if set(x["project_ids"]) & {p for p, _ in z.keys("mass")}
        )
    )


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        z.survey = CensusSourceSurvey(z.editions, z.store.root)
        inventory()
        z.save(OUT / "reading_key.json", regional_inputs())


def reread_images(reviews):
    from au_ree_v3.documents import rendered_page_ocr, OCRConfig
    import hashlib

    model = OCRConfig(os.getenv("AU_REE_TESSDATA", "/usr/share/tesseract-ocr/5/tessdata/eng.traineddata"))
    fingerprint = hashlib.sha256(model.model_path.read_bytes()).hexdigest()
    file = OUT / "images.json"
    seen = z.read(file) if file.exists() else {}
    for items in reviews.values():
        for item in items:
            h = item["sha256"]
            for page in item.get("no_native_text", []):
                key = digest([h, page, fingerprint, model.dpi, model.page_segmentation_mode])
                if key not in seen:
                    raw = rendered_page_ocr(z.store.read(h), page, model)
                    seen[key] = dict(
                        page=page,
                        sha256=h,
                        quote=norm(raw)[:190],
                        ocr_sha256=digest(raw),
                        model_sha256=fingerprint,
                        class_and_reo=bool(TREO.search(raw) and CLASS.search(raw) and FACT.search(raw)),
                    )
                    z.save(file, seen)
                item.setdefault("ocr_review", []).append(seen[key])
    return len(seen)
