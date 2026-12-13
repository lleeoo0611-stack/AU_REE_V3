"""Re-read exact prior snippets in their original layer; retain differing text as a discrepancy."""

import inputs as z
from collections import defaultdict, Counter
from hashlib import sha256
from au_ree_v3.census_binding_resources import BlankPageOCR
from au_ree_v3.census_ocr_worklist import prefetch_image_pages
from au_ree_v3.census_rule_trial_run import MODEL
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey


def prior(i, f):
    return next((r["prior"] for r in z.miss[i, f]["details"].values() if r.get("prior")), None)


def reread():
    keys = z.keys("descriptive")
    originals = [dict(sha256=q["sha256"], kind="pdf") for i, f in keys if (q := prior(i, f))]
    view = CensusSourceSurvey(originals, z.store.root)
    candidates = defaultdict(set)
    for i, f in keys:
        q = prior(i, f)
        if q and "ocr" in q["read_method"] and view.pages(q["sha256"]):
            candidates[q["sha256"]].add(q["page"])
    ocr = BlankPageOCR(view, MODEL, None)
    stats = prefetch_image_pages(candidates, ocr, workers=2)
    rows = []
    for i, f in keys:
        q = prior(i, f)
        if not q:
            continue
        h, p = q["sha256"], q["page"]
        pages = view.pages(h)
        body = pages[p - 1] if len(pages) >= p else ""
        record = {"method": "text_layer"}
        if "ocr" in q["read_method"]:
            record = {"method": "ocr", "ocr_record": ocr.records.get((h, p), {})}
            body = record["ocr_record"].get("text", "")
        match = " ".join(q["quote"].split()) in " ".join(body.split())
        rows.append(
            dict(
                project_id=i,
                column_id=f,
                prior=q,
                read_result="EXACT_READBACK" if match else "TEXT_MISMATCH" if body else "MISSING_TEXT_OR_SOURCE",
                view_sha256=sha256(body.encode()).hexdigest() if body else None,
                **record,
            )
        )
    z.save(
        z.W / "descriptive/witnesses.json.gz",
        dict(records=rows, ocr=stats, model_sha256=sha256(MODEL.read_bytes()).hexdigest()),
    )
    print(stats, Counter(r["read_result"] for r in rows))


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views"):
        reread()
