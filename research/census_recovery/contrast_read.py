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
        visible_operators=Counter(
            op for op, b in page.get_bboxlog() if page.rect.intersects(pymupdf.Rect(b))
        ),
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
    model = Path(
        os.environ.get("FORECAST_OCR_MODEL", "/usr/share/tesseract-ocr/5/tessdata/eng.traineddata")
    )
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


def empty_layer_checks(work, survey, cache):
    """Trace unresolved image work to physical pages, without declaring project inapplicability."""
    from forecast_images import assess

    pending = {}
    for key, row in work.items():
        if row["category"] != "ENGINEERING":
            continue
        proof = row["evidence"]
        pages = {(h, n) for h, n, code in proof.get("issues", []) if code == "OCR_UNREADABLE"}
        pages.update(map(tuple, proof.get("unresolved_images", [])))
        if pages:
            pending[key] = sorted(pages)
    queue = {}
    for h, n in sorted({pair for pairs in pending.values() for pair in pairs}):
        queue.setdefault(h, {"empty_pages": []})["empty_pages"].append(n)
    if not queue:
        return {}
    report, _ = assess(survey, queue, cache)
    model = Path(
        os.environ.get("FORECAST_OCR_MODEL", "/usr/share/tesseract-ocr/5/tessdata/eng.traineddata")
    )
    for h, pages in report.items():
        with pymupdf.open(stream=survey.cas.read(h), filetype="pdf") as pdf:
            for n, row in pages.items():
                row.update(sha256=h, page=n, **inspect(pdf[n - 1], model))
                row["background_only"] = background_only(pdf[n - 1], row)
    return {k: [report[h][n] for h, n in pairs] for k, pairs in pending.items()}


def background_only(page, row):
    """Exclude only unlabelled, simple page decoration or faint repeated template images."""
    if (
        page.get_text().strip()
        or row["status"] == "READ"
        or any(a["tokens"] or a["letters"] for a in row["attempts"])
    ):
        return False
    ops = row["visible_operators"]
    if not ops:
        return row["range"][0] == row["range"][1]
    if set(ops) == {"fill-path"}:
        paths = [p for p in page.get_drawings() if page.rect.intersects(p["rect"])]
        row["path_segments"] = [len(p["items"]) for p in paths]
        return (
            len(paths) == ops["fill-path"] <= 4
            and sum(row["path_segments"]) <= 24
            and all(
                p["type"] == "f"
                and (
                    p["rect"].y1 < page.rect.height / 10
                    or (p["rect"].width > page.rect.width * 0.8 and len(p["items"]) <= 4)
                )
                for p in paths
            )
        )
    return repeated_template(page, row, ops)


def repeated_template(page, row, ops):
    if set(ops) != {"fill-image"} or row["page_role"] != "VISUAL_BLANK":
        return False
    images = page.get_images()
    refs = {img[0] for img in images}
    # A catalogue scan or embedded full-resolution photograph is never a template witness.
    row["image_objects"] = sorted(refs)
    row["shared_with"] = [
        p.number + 1
        for p in page.parent
        if p.get_text().strip() and refs.issubset({a[0] for a in p.get_images()})
    ]
    return (
        0 < len(refs) == ops["fill-image"]
        and len(row["shared_with"]) >= 2
        and all(max(img[2:4]) < 256 for img in images)
    )
