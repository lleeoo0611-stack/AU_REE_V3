"""Deterministic Tesseract TSV positioned in the original PDF display coordinates."""

from contextlib import ExitStack, contextmanager
import csv
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import lru_cache
from hashlib import file_digest, sha256
from importlib.metadata import files
from io import StringIO
import json
from math import isfinite
from pathlib import Path
import re
from shutil import which
from subprocess import SubprocessError

from .documents import DocumentError, OCRConfig, OCRRuntime, ocr_engine_version, run_tesseract, verify_document_sha
from .pdf_parse_cache import PDFViewKey, active_pdf_parse_cache, parser_source_fingerprint

RULE = "positioned-region-ocr-v1"
POINT_COORDINATE_SPACE = "PAGE_DISPLAY_POINTS"


@dataclass(frozen=True, slots=True)
class RegionOCRPolicy:
    sha256: str
    engine: str
    renderer: str
    language: str
    model_sha256: str
    dpi: int
    allowed_dpi: tuple[int, ...]
    page_segmentation_mode: int
    minimum_word_confidence: str


def load_region_ocr_policy(path):
    raw = Path(path).read_bytes()
    data = json.loads(raw)
    if data.pop("schema") != "region-ocr-policy-v1":
        raise ValueError("Unsupported region OCR policy schema")
    policy = RegionOCRPolicy(sha256(raw).hexdigest(), **{**data, "allowed_dpi": tuple(data["allowed_dpi"])})
    if (policy.language != "eng" or not re.fullmatch(r"[a-f0-9]{64}", policy.model_sha256)
            or policy.dpi not in policy.allowed_dpi or not 0 <= Decimal(policy.minimum_word_confidence) <= 100
            or any(type(dpi) is not int or not 72 <= dpi <= 600 for dpi in policy.allowed_dpi)
            or type(policy.page_segmentation_mode) is not int or not 3 <= policy.page_segmentation_mode <= 13):
        raise ValueError("Invalid region OCR pins")
    return policy


@dataclass(frozen=True, slots=True)
class OCRWord:
    text: str
    confidence: str
    low_confidence: bool
    hierarchy: tuple[int, int, int, int]
    bbox: tuple[float, float, float, float]
    raster_bbox: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class OCRImage:
    png: bytes
    clip: tuple[float, float, float, float]
    dpi: int
    raster_origin: tuple[int, int]
    raster_size: tuple[int, int]

    @property
    def sha256(self):
        return sha256(self.png).hexdigest()


@dataclass(frozen=True, slots=True)
class RegionOCRResult:
    source_sha256: str
    physical_page: int
    clip: tuple[float, float, float, float]
    runtime: OCRRuntime
    renderer: str
    renderer_fingerprint: str
    engine_fingerprint: str
    policy_sha256: str
    image_sha256: str
    raster_origin: tuple[int, int]
    raster_size: tuple[int, int]
    words: tuple[OCRWord, ...]
    minimum_word_confidence: str
    point_coordinate_space: str = POINT_COORDINATE_SPACE


def _restore_word(payload):
    return OCRWord(**{**payload, **{key: tuple(payload[key]) for key in ("bbox", "raster_bbox", "hierarchy")}})


def _restore_result(payload):
    return RegionOCRResult(**{
        **payload, **{key: tuple(payload[key]) for key in ("clip", "raster_origin", "raster_size")},
        "runtime": OCRRuntime(**payload["runtime"]), "words": tuple(_restore_word(word) for word in payload["words"]),
    })


def _file_sha(path):
    with Path(path).open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


@lru_cache(maxsize=1)
def _renderer_binary_fingerprint():
    libraries = tuple(entry for entry in files("PyMuPDF") or ()
                      if entry.name.startswith(("_mupdf.", "libmupdf.", "libmupdfcpp."))
                      and any(suffix in entry.name for suffix in (".so", ".dylib", ".pyd", ".dll")))
    if not libraries:
        raise ValueError("MuPDF renderer binary fingerprint unavailable")
    manifest = "\n".join(f"{entry.name}:{_file_sha(entry.locate())}" for entry in sorted(libraries))
    return sha256(manifest.encode()).hexdigest()


@lru_cache(maxsize=1)
def _engine_identity():
    path = which("tesseract")
    if path is None:
        raise ValueError("Pinned Tesseract executable unavailable")
    return ocr_engine_version(), _file_sha(path)


def _normalize_clip(clip):
    if clip is None:
        return None
    coords = tuple(float(coordinate) for coordinate in clip)
    if (len(coords) != 4 or not all(map(isfinite, coords))
            or coords[0] >= coords[2] or coords[1] >= coords[3]):
        raise ValueError("Invalid OCR crop in page display points")
    return coords


def _word_from_tsv(row, image, minimum):
    conf = Decimal(row["conf"])
    left, top, width, height = (int(row[key]) for key in ("left", "top", "width", "height"))
    east, south = left + width, top + height
    if (not 0 <= conf <= 100 or not 0 <= left < east <= image.raster_size[0]
            or not 0 <= top < south <= image.raster_size[1]):
        raise ValueError("Invalid Tesseract word geometry or confidence")
    ox, oy = image.raster_origin
    coords = (ox + left, oy + top, ox + east, oy + south)
    bbox = tuple(round(value * 72 / image.dpi, 6) for value in coords)
    hierarchy = tuple(int(row[key]) for key in ("block_num", "par_num", "line_num", "word_num"))
    return OCRWord(row["text"].strip(), row["conf"], conf < minimum, hierarchy, bbox, (left, top, east, south))


def words_from_tesseract_tsv(tsv, image, minimum):
    """Decode raster-relative OCR words into source display coordinates."""
    rows = csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {"level", "text", "conf", "left", "top", "width", "height", "block_num", "par_num", "line_num", "word_num"}
    if not required.issubset(rows.fieldnames or ()):
        raise ValueError("Tesseract TSV schema mismatch")
    return tuple(_word_from_tsv(row, image, Decimal(minimum)) for row in rows
                 if row["level"] == "5" and row["text"] and row["text"].strip())


@dataclass(frozen=True, slots=True)
class RegionOCRReader:
    source_sha256: str
    policy: RegionOCRPolicy
    model_path: Path
    engine_fingerprint: str
    renderer_fingerprint: str
    document: object

    def _page(self, number):
        document = self.document()
        if type(number) is not int or not 1 <= number <= document.page_count:
            raise ValueError("OCR physical page is outside the original")
        return document[number - 1]

    def page_bounds(self, number):
        return tuple(self._page(number).rect)

    def _dpi(self, dpi):
        resolved = self.policy.dpi if dpi is None else dpi
        if type(resolved) is not int or resolved not in self.policy.allowed_dpi:
            raise ValueError("OCR DPI is outside the pinned policy")
        return resolved

    def render(self, number, clip=None, *, dpi=None):
        """Return the exact crop raster and its origin in the page pixel grid."""
        import pymupdf

        pixels = self._dpi(dpi)
        page = self._page(number)
        bounds = pymupdf.Rect(_normalize_clip(clip) or page.rect)
        if not page.rect.contains(bounds):
            raise ValueError("OCR crop is outside the physical page")
        matrix = pymupdf.Matrix(pixels / 72, pixels / 72)
        raster = page.get_pixmap(matrix=matrix, clip=bounds, colorspace=pymupdf.csGRAY, alpha=False)
        return OCRImage(raster.tobytes("png"), tuple(bounds), pixels, (raster.x, raster.y), (raster.width, raster.height))

    def recognize(self, number, clip=None, *, dpi=None):
        """Replay one crop while keeping all low-confidence words identifiable."""
        if type(number) is not int or number < 1:
            raise ValueError("OCR page must be one-based")
        coordinates, pixels = _normalize_clip(clip), self._dpi(dpi)
        cache = active_pdf_parse_cache()

        def recognize_original():
            return self._recognize(number, coordinates, pixels)

        if cache is None:
            return recognize_original()
        fingerprint = sha256("|".join((self.engine_fingerprint, self.renderer_fingerprint,
                                      parser_source_fingerprint("region_ocr.py", "documents.py"))).encode()).hexdigest()
        key = PDFViewKey(self.source_sha256, "tesseract-tsv", self.policy.engine, fingerprint,
                         {"view": RULE, "page": number, "clip": coordinates, "dpi": pixels,
                          "model_sha256": self.policy.model_sha256, "policy_sha256": self.policy.sha256,
                          "page_segmentation_mode": self.policy.page_segmentation_mode})
        return cache.get_or_build(key, recognize_original, asdict, _restore_result)

    def _recognize(self, number, clip, dpi):
        image = self.render(number, clip, dpi=dpi)
        # The legacy OCRConfig is used for invocation. The raster already has
        # the selected region DPI, including the allowed 400/600 DPI presets.
        config = OCRConfig(self.model_path, self.policy.dpi, self.policy.page_segmentation_mode)
        try:
            tsv = run_tesseract(image.png, config, tsv=True)
        except (OSError, SubprocessError) as error:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "SOURCE_TEXT_UNREADABLE") from error
        if _file_sha(self.model_path) != self.policy.model_sha256:
            raise ValueError("OCR language data changed during recognition")
        return RegionOCRResult(
            self.source_sha256, number, image.clip, OCRRuntime(
                self.policy.engine, self.policy.renderer, self.policy.model_sha256,
                self.policy.language, dpi, self.policy.page_segmentation_mode),
            self.policy.renderer, self.renderer_fingerprint, self.engine_fingerprint,
            self.policy.sha256, image.sha256, image.raster_origin, image.raster_size,
            words_from_tesseract_tsv(tsv, image, self.policy.minimum_word_confidence), self.policy.minimum_word_confidence,
        )


@contextmanager
def open_region_ocr(content, source_sha256, *, model_path, policy):
    """Open a verified original; a cache hit does not open or render the PDF."""
    import pymupdf

    verify_document_sha(content, source_sha256)
    engine, fingerprint = _engine_identity()
    renderer = f"PyMuPDF {pymupdf.VersionBind} / MuPDF {pymupdf.VersionFitz}"
    model = Path(model_path).resolve()
    if (engine != policy.engine or renderer != policy.renderer or model.name != f"{policy.language}.traineddata"
            or _file_sha(model) != policy.model_sha256):
        raise ValueError("OCR engine, renderer, or language data differs from the pinned policy")
    with ExitStack() as stack:
        @lru_cache(maxsize=1)
        def original():
            document = stack.enter_context(pymupdf.open(stream=content, filetype="pdf"))
            if document.needs_pass:
                raise ValueError("Cannot render an unopened encrypted PDF")
            return document

        yield RegionOCRReader(source_sha256, policy, model, fingerprint, _renderer_binary_fingerprint(), original)
