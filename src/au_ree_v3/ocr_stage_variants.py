"""Deterministic alternative OCR image reads for a shadow audit."""

from dataclasses import replace
from io import BytesIO
import re

from .documents import OCRConfig, run_tesseract
from .ocr_benchmark import within
from .region_ocr import words_from_tesseract_tsv


PREPROCESSING = 'grayscale-linear-autocontrast-trim-0.25-percent-v1'
CELL_WHITELIST = '0123456789.,+-%'
_NUMERIC = re.compile(r'^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?$', re.ASCII)
_MEASURE_ROLES = {'ore_mt', 'grade', 'contained_treo_kt'}


def contrast_variant(image):
    """Stretch intensity without changing size, coordinates or drawn glyph shapes."""
    from PIL import Image, ImageOps

    with Image.open(BytesIO(image.png)) as raw:
        grayscale = raw.convert('L')
        candidate = ImageOps.autocontrast(grayscale, cutoff=(0.25, 0.25))
        if grayscale.tobytes() == candidate.tobytes():
            return image
        stream = BytesIO()
        candidate.save(stream, format='PNG')
    return replace(image, png=stream.getvalue())


def read_variant(image, policy, model_path, *, psm=None, whitelist=None):
    """Use the pinned language and renderer geometry for a candidate-only view."""
    config = OCRConfig(model_path, min(image.dpi, 300), psm or policy.page_segmentation_mode)
    output = run_tesseract(image.png, config, tsv=True, whitelist=whitelist)
    return words_from_tesseract_tsv(output, image, policy.minimum_word_confidence)


def _numeric_slots(review, words):
    """Return only unambiguous numeric positions with existing typed column evidence."""
    skip = set()
    by_index = {}
    for row in review['rows']:
        if row['table_kind'] != 'MINERAL_RESOURCE' or row['category'] is None:
            continue
        for cell in row['cells']:
            role = cell['variable']
            if not (role in _MEASURE_ROLES or role and role.endswith('_ppm')) or not cell['raw_unit']:
                continue
            candidates = [index for index, word in enumerate(words) if within(word.bbox, cell['bbox'])]
            if len(candidates) == 1:
                index = candidates[0]
                if index in by_index and by_index[index] != (role, cell['bbox']):
                    skip.add(index)
                by_index[index] = role, cell['bbox']
    return {index: pair for index, pair in sorted(by_index.items())
            if index not in skip and _NUMERIC.fullmatch(words[index].text)}


def _cell_clip(bbox, image):
    left, top, right, bottom = bbox
    a, b, c, d = image.clip
    return max(a, left-2), max(b, top-2), min(c, right+2), min(d, bottom+2)


def read_numeric_cells(reader, page, image, normalized, review, policy, model_path):
    """Re-read one independently located numeric cell at a time without using expected values."""
    words = list(normalized)
    trials = []
    for index, (role, bbox) in _numeric_slots(review, normalized).items():
        isolated = contrast_variant(reader.render(page, clip=_cell_clip(bbox, image)))
        proposal = read_variant(isolated, policy, model_path, psm=7, whitelist=CELL_WHITELIST)
        usable = (len(proposal) == 1 and not proposal[0].low_confidence
                  and bool(_NUMERIC.fullmatch(proposal[0].text)) and within(proposal[0].bbox,bbox,margin=2))
        if usable:
            # Preserve original layout witness; the crop provides a literal alternative token and its confidence.
            words[index] = replace(normalized[index], text=proposal[0].text, confidence=proposal[0].confidence,
                                   low_confidence=proposal[0].low_confidence)
        trials.append({'word_index':index,'role':role,'bbox':bbox,'crop_sha256':isolated.sha256,
                       'tokens':[word.text for word in proposal],'accepted_lexical_read':usable})
    return tuple(words), trials


def consensus_words(original, normalized, segmented, trials, *, contrast_has_distinct_pixels):
    """Use two distinct literal reads for an alternative and abstain on disagreement."""
    rejected = set()
    for trial in trials:
        i = trial['word_index']
        before = normalized[i]
        native = [word for word in original if within(word.bbox, before.bbox, margin=2)]
        raw = native[0] if len(native) == 1 else None
        after = segmented[i]
        distinct_base = raw is not None and not raw.low_confidence and contrast_has_distinct_pixels
        agreed = trial['accepted_lexical_read'] and (after.text == before.text and not before.low_confidence
                                                   or distinct_base and after.text == raw.text)
        if not agreed:
            rejected.add(i)
    return tuple(word for i, word in enumerate(segmented) if i not in rejected), len(rejected)
