"""Separate unrelated timeline captions, conditional targets and commodity headings in publication context."""

from disclosure_review import *
from au_ree_v3.census_binding_ocr import OCRPreviewReader, positioned_ocr_candidates
from au_ree_v3.census_resource_review import CONDITIONAL_ESTIMATE
from au_ree_v3.census_applicability import explicit_absence_quotes
from dataclasses import asdict
from au_ree_v3.region_ocr import load_region_ocr_policy, open_region_ocr

REE = re.compile(r"\b(?:TREO|REOs?|HREEs?|REEs?|rare.earths?|NdPr|monazite|xenotime)\b", re.I)
RES = re.compile(r"\b(?:MRE|resource\w*)\b", re.I)


def adjudicate(i, h, hit):
    window = hit["context_quote"]
    quote = hit["quote"]
    if CONDITIONAL_ESTIMATE.search(window) and re.search(
        r"(?i)\b(?:subject to|milestone shares?|subject to shareholder|within \d+ years)\b", window
    ):
        return "CONTINGENT_MILESTONE"
    if re.search(r"(?i)\b(?:iron ore|lithium oxide|gold|copper metal|nickel)\b", quote) and not REE.search(quote):
        return "NON_REE_QUANTITY"
    if not pat[i].search(window):
        return "NO_LOCAL_PROPERTY_LINK"
    if not REE.search(window):
        return "NO_LINKED_REE_BASIS"
    if hit["read_method"] == "ocr":
        return "VERIFY_TIMELINE_LAYOUT"
    return "NO_SCOPED_REE_ASSERTION"


def lane_position(i, h, hit):
    store = z.store if z.store.path(h).exists() else C
    preview = OCRPreviewReader(
        CensusSourceSurvey([], store.root), model, Path("config/research_profiles/region_ocr_v1.json")
    )
    raw = preview.positioned(h, hit["page"])
    if not raw:
        return dict(status="OCR_UNREADABLE")
    aliases = {
        token.lower()
        for s in bindings[i]["names"]
        for token in re.findall(r"[A-Za-z]{4,}", s)
        if token.lower() not in ("project", "exploration", "rare", "earth")
    }
    names = [w for w in raw.words if w.text.strip(" ,.:;").lower() in aliases]
    facts = [w for w in raw.words if re.fullmatch(r"(?i)(?:MRE|TREO|resources?|\d{2,}Mt)", w.text)]
    result = dict(
        names=[asdict(w) for w in names],
        facts=[asdict(w) for w in facts],
        page=hit["page"],
        sha256=h,
        ocr_policy=preview.policy.sha256,
    )
    align = [f for f in facts if any(n.bbox[0] <= sum(f.bbox[::2]) / 2 <= n.bbox[2] for n in names)]
    result["status"] = "SEPARATE_X_RANGES" if names and facts and not align else "LABEL_NOT_SAFELY_BOUND"
    return result


def process():
    positions = {}
    for f in sorted((S / "verified").glob("*.gz")):
        d = z.read(f)
        h = d["sha256"]
        for i, s in d["projects"].items():
            records = []
            for r in s["ambiguous"]:
                role = adjudicate(i, h, r)
                item = dict(page=r["page"], quote=r["quote"], why=role)
                if role == "VERIFY_TIMELINE_LAYOUT":
                    item["positioned"] = lane_position(i, h, r)
                records.append(item)
            for n in s["documents"][0]["unreadable"]:
                store = z.store if z.store.path(h).exists() else C
                with pymupdf.open(stream=store.read(h), filetype="pdf") as doc:
                    pixmap = doc[n - 1].get_pixmap(dpi=200, colorspace=pymupdf.csGRAY, alpha=False)
                    ratio, rgb = pixmap.color_topusage()
                rec = dict(
                    page=n,
                    why="BLANK_PAGE" if ratio == 1.0 and rgb == b"\xff" else "OCR_UNREADABLE",
                    image_sha256=sha256(pixmap.samples).hexdigest(),
                    dominant_fraction=ratio,
                )
                if rec["why"] == "OCR_UNREADABLE":
                    policy = load_region_ocr_policy(Path("config/research_profiles/region_ocr_v1.json"))
                    with open_region_ocr(store.read(h), h, model_path=model, policy=policy) as opened:
                        for dpi in policy.allowed_dpi:
                            o = opened.recognize(n, dpi=dpi)
                            words = [w.text for w in o.words if not w.low_confidence]
                            rec.setdefault("retry", []).append(dict(dpi=dpi, count=len(words), words=words[:20]))
                            if words:
                                rec["why"] = (
                                    "EXTRA_OCR_REQUIRES_REVIEW"
                                    if RES.search(" ".join(words)) or REE.search(" ".join(words))
                                    else "READ_BY_POSITIONED_OCR"
                                )
                                break
                        if rec["why"] == "OCR_UNREADABLE":
                            x0, y0, x1, y1 = opened.page_bounds(n)
                            for y in (0, 0.25, 0.50, 0.75):
                                region = (x0, y * y1, x1, min(1.0, y + 0.28) * y1)
                                o = opened.recognize(n, region, dpi=400)
                                words = [w.text for w in o.words if not w.low_confidence]
                                rec.setdefault("strips", []).append(
                                    dict(bounds=region, dpi=400, count=len(words), words=words[:25])
                                )
                            total = sum(len(q["words"]) for q in rec["strips"])
                            text = " ".join(w for q in rec["strips"] for w in q["words"])
                            if total >= 4 and not RES.search(text) and not REE.search(text):
                                rec["why"] = "READ_BY_POSITIONED_OCR"
                records.append(rec)
            if records:
                positions.setdefault(i, {})[h] = records
    z.save(S / "positioned.json.gz", positions)
    print(Counter(r["why"] for v in positions.values() for arr in v.values() for r in arr))


if __name__ == "__main__":
    with using_pdf_parse_cache(W / "views"):
        process()
