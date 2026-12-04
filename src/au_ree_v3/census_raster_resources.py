"""Validate reported Census quantities from positioned raster resource tables."""

import csv
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import re
from subprocess import SubprocessError

from .census_display_evidence import display_temporal, source_anchor
from .development import bind_native_quote
from .documents import DocumentError, OCRConfig, ocr_engine_version, run_tesseract
from .normalization import exact_unit_exponent, reported_interval

PROFILE = "census_raster_resources_v1"
_SCHEMA = "census-raster-resources-v1"
_MODEL = Path("/usr/share/tesseract-ocr/5/tessdata/eng.traineddata")
_COLUMNS = (
    ("ore_mt", "Mt", "Mt", "ORE"),
    ("treo_grade", "ppm", "ppm", "TREO"),
    ("treo_kt", "t", "kt", "TREO"),
)
_CLASSES = {"Indicated": ("mi", "INDICATED_ONLY"), "Inferred": ("inf", "INFERRED_ONLY")}
_CONTROLS = {
    "tonnage_header": "Classification Type Mt", "grade_header": "TREO ppm",
    "contained_header": "TREO tonnes", "block_heading": "Total", "method": "ISR & OP",
}
_SUMMARY_QUANTITY = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_NATIVE_SUMMARY = re.compile(
    rf"(?P<category>Indicated|Inferred) Mineral Resource of (?P<ore_mt>{_SUMMARY_QUANTITY}) Mt "
    rf"at (?P<treo_grade>{_SUMMARY_QUANTITY}) ppm TREO(?: representing [0-9]+% of the total inventory)?",
    re.I,
)


def _raster(content, page_number, profile, engine, model):
    """Read the original embedded raster where its printed caption points."""
    import pymupdf
    from PIL import Image, __version__ as pillow_version

    renderer = f"PyMuPDF {pymupdf.VersionBind} / MuPDF {pymupdf.VersionFitz}"
    if (ocr_engine_version() != engine["engine"] or renderer != engine["renderer"]
            or pillow_version != profile["pillow_version"]
            or sha256(model.read_bytes()).hexdigest() != engine["model_sha256"]):
        raise ValueError("Raster resource runtime differs from its pinned profile")
    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        page = pdf[page_number - 1]
        caption, = page.search_for(profile["caption"])
        images = [image for image in page.get_image_info(xrefs=True)
                  if [round(n, 3) for n in image["bbox"]] == profile["image_box"]]
        image, = images
        if not image["xref"] or not 0 <= image["bbox"][1] - caption.y1 <= 30:
            raise ValueError("Expected resource image does not follow its printed caption")
        encoded = pdf.extract_image(image["xref"])["image"]
    with Image.open(BytesIO(encoded)) as embedded:
        raster = embedded.convert("RGB")
    if sha256(raster.tobytes()).hexdigest() != profile["pixels_sha256"]:
        raise ValueError("Resource raster pixels differ from the original witness")
    return raster.convert("L")


def _positioned_crop(raster, position, scale, cutoff):
    from PIL import Image, ImageOps

    x0, y0, x1, y1 = position["box"]
    if not (0 <= x0 < x1 <= raster.width and 0 <= y0 < y1 <= raster.height):
        raise ValueError("Resource cell crop lies outside the original image")
    crop = raster.crop(position["box"])
    if position.get("invert"):
        crop = ImageOps.invert(crop)
    crop = ImageOps.autocontrast(crop).resize((crop.width * scale, crop.height * scale), Image.Resampling.BICUBIC)
    if cutoff is not None:
        crop = crop.point(lambda level: 0 if level < cutoff else 255)
    png = BytesIO()
    ImageOps.expand(crop, border=20, fill=255).save(png, format="PNG")
    return png.getvalue()


def agreed_raster_text(reads, confidence):
    """Require distinct readable views with the same literal spelling and punctuation."""
    a, b = reads
    if a["render_sha256"] == b["render_sha256"] or not (a["tokens"] and b["tokens"]):
        raise ValueError("Resource cell lacks two independent rendered views")
    if min(Decimal(word["confidence"]) for view in reads for word in view["tokens"]) < Decimal(confidence):
        raise ValueError("Resource cell token has low OCR confidence")
    values = [" ".join(word["text"] for word in view["tokens"]) for view in reads]
    if values[0].casefold() != values[1].casefold():
        raise ValueError("Resource cell views disagree")
    return values[0]


def _read_position(raster, position, model, engine, *, number=False):
    config = OCRConfig(model, engine["dpi"], position["psm"])
    views = []
    for scale, cutoff in position["views"]:
        png = _positioned_crop(raster, position, scale, cutoff)
        output = run_tesseract(png, config, tsv=True, whitelist="0123456789.," if number else None)
        words = [{"text": row["text"], "confidence": row["conf"]} for row in
                 csv.DictReader(StringIO(output), delimiter="\t") if row["level"] == "5" and row["text"]]
        views.append({"render_sha256": sha256(png).hexdigest(), "tokens": words, "scale": scale, "mask_threshold": cutoff})
    return {"box_image_pixels": position["box"], "text": agreed_raster_text(views, engine["minimum_word_confidence"]),
            "views": views}


def verify_resource_raster_precision(ore_mt, grade_ppm, contained_tonnes):
    """Require intersecting printed intervals, keeping containment as a raw input."""
    ore, grade, contained = (reported_interval(token) for token in (ore_mt, grade_ppm, contained_tonnes))
    if not ore[0] > 0 or not 0 < grade[0] <= 1_000_000 or not contained[0] > 0:
        raise ValueError("Invalid published resource quantity")
    if max(ore[1] * grade[1], contained[1]) > min(ore[2] * grade[2], contained[2]):
        raise ValueError("Printed tonnage, grade and contained mass intervals disagree")
    return ore, grade, contained


def native_resource_summary(quote, category):
    """Read only an explicit single-class ore and TREO pair from the publisher's summary."""
    matched = _NATIVE_SUMMARY.fullmatch(quote)
    if not matched or matched["category"].casefold() != category.casefold():
        raise ValueError("Native estimate summary differs from the raster class or basis")
    return {key: matched[key] for key in ("ore_mt", "treo_grade")}


def _native_witnesses(pdf, source_key, pin):
    native = pin.get("native_summary")
    if native is None:
        return {}
    page = native["physical_page"]
    scope = bind_native_quote(pdf, source_key, page, native["scope_quote"], "RESOURCE_NATIVE_QUANTITY_SCOPE")
    quantity = bind_native_quote(pdf, source_key, page, native["quote"], "RESOURCE_NATIVE_QUANTITY_WITNESS")
    if not 0 < quantity.text_span["start"] - scope.text_span["end"] <= 900:
        raise ValueError("Native quantity summary does not follow its resource scope")
    tokens = native_resource_summary(quantity.quote, pin["controls"]["classification"]["literal"])
    return {key: {"text": token, "native_summary_anchor": quantity.to_dict(), "scope_anchor": scope.to_dict()}
            for key, token in tokens.items()}


def _read_resource_row(raster, pin, model, engine, native):
    category = pin["controls"]["classification"]["literal"]
    expected = {**_CONTROLS, "classification": category}
    if category not in _CLASSES or expected != {key: item["literal"] for key, item in pin["controls"].items()}:
        raise ValueError("Unsupported classified raster resource layout")
    image = pin["quantities"]
    row_boxes = [pin["controls"][key]["box"] for key in ("classification", "method")]
    row_boxes.extend(position["box"] for position in image.values())
    if len({(box[1], box[3]) for box in row_boxes}) != 1:
        raise ValueError("Resource quantities must align with the classified raster row")
    controls = {name: _read_position(raster, position, model, engine) for name, position in pin["controls"].items()}
    for name, control in controls.items():
        if control["text"].casefold() != pin["controls"][name]["literal"].casefold():
            raise ValueError("Resource raster row or header label differs")
    if native.keys() & image.keys() or (native.keys() | image.keys()) != {key for key, *_ in _COLUMNS}:
        raise ValueError("Resource quantity slots have missing or competing witnesses")
    readings = {**native, **{key: _read_position(raster, position, model, engine, number=True)
                             for key, position in image.items()}}
    intervals = verify_resource_raster_precision(*(readings[key]["text"] for key, *_ in _COLUMNS))
    return readings, intervals, controls


def _statement_context(entries, pin):
    parent, = [item for item in entries.get("mre_scope", ())
               if item["statement_id"] == pin["statement_id"] and item["evidence"].get("sha256") == pin["source_sha256"]]
    if not parent["statement_date"] or parent["scope"] != pin["scope"]:
        raise ValueError("Resource image has no matching estimate scope and date")
    return parent


def _scoped_raster_facts(entries, pin, edition, temporal, survey, engine):
    parent = _statement_context(entries, pin)
    digest, page = edition["sha256"], pin["physical_page"]
    pdf = survey.document(digest)
    if pdf is None:
        return
    notes = [bind_native_quote(pdf, edition["source_key"], note["physical_page"], note["quote"], "RESOURCE_IMAGE_SCOPE")
             for note in pin["native_context"]]
    native = _native_witnesses(pdf, edition["source_key"], pin)
    raster = _raster(survey.cas.read(digest), page, pin, engine, _MODEL)
    readings, intervals, controls = _read_resource_row(raster, pin, _MODEL, engine, native)
    if sha256(_MODEL.read_bytes()).hexdigest() != engine["model_sha256"]:
        raise ValueError("Raster resource model changed during recognition")
    prefix, category = _CLASSES[pin["controls"]["classification"]["literal"]]
    for (key, raw_unit, unit, basis), (central, lower, upper) in zip(_COLUMNS, intervals, strict=True):
        if key in native:
            continue
        reading = readings[key]
        exponent = exact_unit_exponent(raw_unit, unit)
        output = format(central.scaleb(exponent), "f")
        proof = source_anchor(
            edition, page=page, quote=reading["text"], published_at=temporal.publication_date or "",
            locator=f"PDF page {page}, {pin['caption']}, raster pixels {reading['box_image_pixels']}",
            rule=_SCHEMA, temporal_decision_id=temporal.decision_id, model_sha256=engine["model_sha256"],
            tesseract=engine["engine"], renderer=engine["renderer"], pillow_version=pin["pillow_version"],
            pixels_sha256=pin["pixels_sha256"], image_bbox_points=pin["image_box"], position=reading,
            row_witnesses=controls, exact_source_context=[note.to_dict() for note in notes],
            quantity_reconciliation=readings, estimate_scope=parent["evidence"], unit_exponent=exponent,
        )
        yield f"{prefix}_{key}", output, proof, {
            "raw_value": reading["text"], "raw_unit": raw_unit, "unit": unit, "basis": basis,
            "material": "WHOLE_ORE", "category": category, "scope": parent["scope"],
            "statement_id": parent["statement_id"], "statement_date": parent["statement_date"],
            "native_precision": [format(x.scaleb(exponent), "f") for x in (lower, upper)],
        }


def _source_rows(cases):
    for pin in cases:
        yield pin
        for row in pin.get("additional_rows", ()):
            yield {**pin, "controls": {**pin["controls"], **row["controls"]},
                   "quantities": row["quantities"], "native_summary": row["native_summary"]}


def raster_resource_facts(entries, project, scoped, survey, qualified, inputs):
    profile = inputs.get(PROFILE)
    if profile is None:
        return
    if profile["schema"] != _SCHEMA:
        raise ValueError("Unexpected resource raster profile")
    for pin in _source_rows(profile["cases"]):
        if pin["project_id"] != project.project_id or not (edition := scoped.get(pin["source_sha256"])):
            continue
        temporal = display_temporal(qualified, edition)
        if not temporal or temporal.status != "ELIGIBLE" or edition["receipt_sha256"] != pin["source_capture_sha256"]:
            continue
        try:
            facts = tuple(_scoped_raster_facts(entries, pin, edition, temporal, survey, inputs["region_ocr_v1"]))
        except (DocumentError, ImportError, IndexError, OSError, SubprocessError, ValueError):
            continue
        yield from (fact for fact in facts if not entries.get(fact[0]))
