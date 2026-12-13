"""Re-read pages without a text layer and retain hashes for both OCR and visual blank checks."""

from hashlib import sha256
from pathlib import Path
import os, re
from au_ree_v3.documents import OCRConfig, run_tesseract
from au_ree_v3.census_binding_resources import BlankPageOCR
from au_ree_v3.census_ocr_worklist import prefetch_image_pages
from forecast_scan import AREA, panels, z
from au_ree_v3.pdf_parse_cache import using_pdf_parse_cache


def assess(survey, records, cache):
    import pymupdf

    model = Path(os.environ.get("FORECAST_OCR_MODEL", "/usr/share/tesseract-ocr/5/tessdata/eng.traineddata"))
    ocr = BlankPageOCR(survey, model, None, cache=cache)
    queue = {h: r["empty_pages"] for h, r in records.items() if r["empty_pages"]}
    stats = prefetch_image_pages(queue, ocr, workers=2)
    evidence = {}
    for h, pages in queue.items():
        result = {}
        with pymupdf.open(stream=survey.cas.read(h), filetype="pdf") as source:
            for n in pages:
                read = ocr.records[h, n]
                pix = source[n - 1].get_pixmap(dpi=80, colorspace=pymupdf.csGRAY, alpha=False)
                ink = sum(a < 220 for a in pix.samples)
                retry = []
                if ink and read["status"] != "READ":
                    for mode in (11, 3):
                        image = source[n - 1].get_pixmap(dpi=220, alpha=False).tobytes("png")
                        text = run_tesseract(image, OCRConfig(model, dpi=220, page_segmentation_mode=mode))
                        retry.append(
                            dict(
                                dpi=220,
                                psm=mode,
                                page_image_sha256=sha256(image).hexdigest(),
                                text_len=len(text.strip()),
                            )
                        )
                        if text.strip():
                            read = dict(
                                status="READ",
                                text=text,
                                dpi=220,
                                page_segmentation_mode=mode,
                                page_image_sha256=sha256(image).hexdigest(),
                            )
                            break
                item = {k: v for k, v in read.items() if k != "text"}
                item.update(
                    sparse_pass=retry,
                    grey_80dpi_ink_pixels=ink,
                    text_digest=sha256(read.get("text", "").encode()).hexdigest(),
                    signals=list(panels(read.get("text", ""))),
                    model=ocr.model_fingerprint,
                )
                if not ink:
                    item["page_role"] = "VISUAL_BLANK"
                elif read["status"] != "READ":
                    item["page_role"] = "UNREADABLE_IMAGE"
                else:
                    item["page_role"] = "OCR_LEAD_ONLY"
                result[n] = item
        evidence[h] = result
    return evidence, stats


if __name__ == "__main__":
    with using_pdf_parse_cache(z.W / "views") as cache:
        ev, stats = assess(z.survey, z.read(AREA / "originals.json.gz"), cache)
        z.save(AREA / "images.json", ev)
        print(stats, cache.statistics())
