"""Check clipping and low contrast on unresolved OCR pages before asserting a documentary gap."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
import io, os, re, pymupdf
from PIL import Image, ImageOps
from au_ree_v3.documents import OCRConfig, run_tesseract
import inputs as z


def inspect(page, model):
    pix = page.get_pixmap(dpi=216, colorspace=pymupdf.csGRAY, alpha=False)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    lo, hi = image.getextrema()
    rec = dict(
        pixels_sha256=sha256(pix.samples).hexdigest(),
        range=[lo, hi],
        visible_operators=Counter(op for op, b in page.get_bboxlog() if page.rect.intersects(pymupdf.Rect(b))),
        attempts=[],
    )
    if lo == hi:
        return rec
    grey = ImageOps.autocontrast(image)
    if Counter(pix.samples).most_common(1)[0][0] < (lo + hi) / 2:
        grey = ImageOps.invert(grey)
    for mode in (3, 11):
        out = io.BytesIO()
        grey.save(out, "PNG", dpi=(216, 216))
        t = run_tesseract(out.getvalue(), OCRConfig(model, dpi=216, page_segmentation_mode=mode))
        rec["attempts"].append(
            dict(
                psm=mode,
                letters=len(re.findall("[a-zA-Z]", t)),
                tokens=re.findall(r"\b\w{3,}\b", t)[:40],
                text_sha256=sha256(t.encode()).hexdigest(),
            )
        )
    return rec


def run():
    model = Path(os.environ.get("FORECAST_OCR_MODEL", "/usr/share/tesseract-ocr/5/tessdata/eng.traineddata"))
    records = []
    for h, pages in z.read(z.W / "forecast/images.json").items():
        for n, row in pages.items():
            if not row.get("detail") == "EMPTY_OCR_TEXT":
                continue
            with pymupdf.open(stream=z.store.read(h), filetype="pdf") as doc:
                r = dict(
                    sha256=h,
                    page=int(n),
                    model=sha256(model.read_bytes()).hexdigest(),
                    **inspect(doc[int(n) - 1], model),
                )
                records.append(r)
                print(h[:7], n, r["range"], [a["tokens"] for a in r["attempts"]], flush=True)
    z.save(z.W / "forecast/contrast.json", records)


if __name__ == "__main__":
    run()
