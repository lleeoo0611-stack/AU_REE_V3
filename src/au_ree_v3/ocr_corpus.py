"""Build a verified training corpus from visible glyphs in exact PDF editions."""

from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .contracts import canonical_json
from .ocr_benchmark import literal_text, visible_lines
from .region_ocr import load_region_ocr_policy, open_region_ocr
from .sources import ContentStore, IntegrityError


SCHEMA = "source-visible-ocr-corpus-v1"
_RESOURCE = re.compile(r"\b(?:mineral resource|JORC|TREO|contained REO)\b", re.I)
_RELAY = re.compile(r"(?:^| )(?:asx|exchange|announcement|disclosure)(?: |$)", re.I)
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_TEXT = re.compile(r"\w", re.UNICODE)
_ABN = re.compile(r"\bABN\s*[:–-]?\s*((?:[0-9]\s*){11})(?![0-9])", re.I)
_LISTING = re.compile(r"\bASX(?:\s+(?:code|ticker))?\s*[:–-]\s*([A-Z][A-Z0-9]{1,5})\b", re.I)


def _digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def _issuer(name):
    words = re.findall(r"[a-z0-9]+", (name or "").casefold())
    while words and words[-1] in {"ltd", "limited", "plc", "pty", "inc", "corp"}:
        words.pop()
    return " ".join(words)


def _publisher(name):
    issuer = _issuer(name)
    return issuer if issuer and "." not in (name or "") and not _RELAY.search(issuer) else ""


def _editions(manifest):
    editions = defaultdict(list)
    for item in manifest["editions"]:
        if (item["kind"], item["integrity"], item["temporal_decision"]["status"]) == ("pdf", "EXACT_SHA", "ELIGIBLE"):
            editions[item["sha256"]].append(item)
    return editions


def _original_identifiers(args):
    import pymupdf

    store, digest = args
    try:
        body = store.read(digest)
    except (FileNotFoundError, IntegrityError):
        return (), ()
    with pymupdf.open(stream=body, filetype="pdf") as pdf:
        if pdf.needs_pass or not pdf.page_count:
            return (), ()
        face = pdf[0].get_text()
        title = literal_text((pdf.metadata or {}).get("title", "") or "").casefold()
    direct = {"abn:" + re.sub(r"\D", "", match) for match in _ABN.findall(face)}
    direct.update("asx:" + value.upper() for value in _LISTING.findall(face))
    families = {f"pdf-title:{title}"} if len(title.split()) >= 5 and not title.startswith("microsoft") else set()
    return tuple(sorted(direct)), tuple(sorted(families))


def _provenance(editions, developers, known_family, original):

    projects = {key for item in editions for key in item["project_ids"]}
    issuers = {_issuer(developers.get(key)) for key in projects}
    issuers.update(_publisher(item.get("publisher")) for item in editions)
    direct, original_families = original
    issuers.update(direct)
    families = set(known_family) | set(original_families)
    related = set()
    for item in editions:
        families.update("source-key:" + key for key in item["source_keys"])
        url = urlsplit(item["final_url"])
        if url.netloc and url.path:
            families.add("url:" + url.netloc.lower() + url.path)
        related.update(item.get("same_url_predecessor_sha256", ()))
        related.update(item.get("historical_reference_sha256", ()))
    return {"project_ids": sorted(projects), "issuer_ids": sorted(issuers - {""}),
            "family_ids": sorted(families), "edition_links": sorted(item for item in related if _SHA.fullmatch(item)),
            "original_issuer_ids": direct}


def connected_source_partitions(provenance, fixed_digests):
    """Freeze a component across edition, project, issuer and report-family keys."""
    adjacent = defaultdict(set)
    for digest, entry in provenance.items():
        source = ("source", digest)
        adjacent[source]
        keys = [(name, value) for name in ("project_ids", "issuer_ids", "family_ids") for value in entry[name]]
        keys.extend(("source", value) for value in entry["edition_links"])
        for key in keys:
            adjacent[source].add(key)
            adjacent[key].add(source)
    pending = set(adjacent)
    groups = {}
    while pending:
        stack = [min(pending)]
        connected = set()
        while stack:
            key = stack.pop()
            if key not in connected:
                connected.add(key)
                stack.extend(adjacent[key] - connected)
        pending.difference_update(connected)
        sources = {value for key, value in connected if key == "source"}
        group = _digest(sorted(connected))
        fixed = bool(sources & fixed_digests)
        partition = "fixed_family_excluded" if fixed else ("holdout" if int(group[:8], 16) % 5 == 0 else "train")
        groups.update((digest, (group, partition)) for digest in sources if digest in provenance)
    return groups


def read_fixed_holdout(path, store):
    """Preserve original R85 labels and pixels byte for byte."""
    raw = Path(path).read_bytes()
    legacy = json.loads(raw)
    previous_groups = defaultdict(set)
    fixed = []
    for item in legacy:
        digest = item["source_sha256"]
        previous_groups[digest].add("frozen-r85:" + item["source_family_sha256"])
        if item["split"] != "HOLDOUT":
            continue
        image_sha, text_sha = item["png_sha256"], item["text_sha256"]
        store.read(image_sha)
        store.read(text_sha)
        fixed.append({"source_sha256": digest, "physical_page": item["physical_page"],
                      "bbox": item["clip"], "text_bbox": item["text_bbox"], "partition": "fixed_holdout",
                      "image_sha256": image_sha, "text_sha256": text_sha,
                      "resource_table": item["resource_table_line"]})
    if len(fixed) != 32:
        raise ValueError("R85 fixed holdout must retain all 32 lines")
    return sha256(raw).hexdigest(), fixed, previous_groups


@contextmanager
def _packed_store(path):
    path = Path(path)
    temp = path.with_suffix(".writing")
    known = set()
    try:
        with ZipFile(temp, "w", compression=ZIP_STORED) as archive:
            def put(payload):
                digest = sha256(payload).hexdigest()
                if digest not in known:
                    archive.writestr(ZipInfo(f"objects/{digest}"), payload)
                    known.add(digest)
                return digest
            yield put
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _scan_pages(document, digest, sample_pages):
    candidates = []
    scanned = Counter()
    for index, page in enumerate(document):
        text = page.get_text()
        scanned["physical_pages"] += 1
        if not text.strip():
            continue
        scanned["pages_with_text"] += 1
        is_resource = bool(_RESOURCE.search(text))
        scanned["pages_with_resource_context"] += int(is_resource)
        rank = _digest([SCHEMA, digest, index + 1])
        candidates.append((not is_resource, rank, index))
    ordered = sorted(candidates)
    # Give resource disclosure pages half the budget and retain independent prose examples.
    resources = [row for row in ordered if not row[0]][:sample_pages // 2]
    prose = [row for row in ordered if row[0]][:sample_pages - len(resources)]
    selected = resources + prose
    remaining = sample_pages - len(selected)
    selected += [row for row in ordered if row not in selected][:remaining]
    return sorted(row[2] for row in selected), scanned


def _page_lines(page):
    import pymupdf

    lines = visible_lines(page, tuple(page.rect))
    rectangles = [tuple(pymupdf.Rect(box) * page.rotation_matrix) for kind, box in page.get_bboxlog()
                  if kind == "fill-image"]
    for line in lines:
        x0, y0, x1, y1 = line.bbox
        if (not 5 <= len(line.text) <= 160 or not _TEXT.search(line.text) or not 10 <= x1 - x0
                or not 4 <= y1 - y0 <= 36):
            continue
        if any(min(x1, b[2]) > max(x0, b[0]) and min(y1, b[3]) > max(y0, b[1]) for b in rectangles):
            continue
        yield line


def _line_crop(reader, page, line):
    import pymupdf

    bounds = reader.page_bounds(page)
    x0, y0, x1, y1 = line.bbox
    clip = max(bounds[0], x0 - 1.5), max(bounds[1], y0 - .25), min(bounds[2], x1 + 1.5), min(bounds[3], y1 + .25)
    image = reader.render(page, clip)
    raster = pymupdf.Pixmap(image.png)
    pixels = raster.samples
    stride = raster.stride
    zoom = image.dpi / 72
    ox, oy = image.raster_origin
    # Verify foreground contrast in every word's own display position. PDF
    # paint verification comes from visible_lines; no OCR output labels the crop.
    for _, (left, top, right, bottom) in line.token_boxes:
        lx, rx = max(0, round(left * zoom - ox)), min(raster.width, round(right * zoom - ox))
        ty, by = max(0, round(top * zoom - oy)), min(raster.height, round(bottom * zoom - oy))
        area = b"".join(pixels[row * stride + lx:row * stride + rx] for row in range(ty, by))
        if not area or max(area) - min(area) < 32:
            return None
    return image


def _unique_line_records(reader, document, digest, page_indices, limit, seen):
    counts = Counter()
    candidates = []
    for index in page_indices:
        for line in _page_lines(document[index]):
            candidates.append((not line.resource_table, _digest([digest, index, line.bbox]), index + 1, line))
    counts["painted_line_candidates"] = len(candidates)
    pairs = []
    for _, _, page, line in sorted(candidates, key=lambda item: item[:3]):
        normalized = literal_text(line.text).casefold()
        if len(pairs) >= limit:
            break
        if normalized in seen["text"]:
            counts["exact_text_duplicates"] += 1
            continue
        image = _line_crop(reader, page, line)
        if image is None:
            counts["visible_ink_unconfirmed"] += 1
            continue
        if image.sha256 in seen["image"]:
            counts["exact_image_duplicates"] += 1
            continue
        seen["text"].add(normalized)
        seen["image"].add(image.sha256)
        pairs.append((page, line, image))
    return counts, pairs


def _source_lines(args):
    import pymupdf

    store, digest, model, policy, sample_pages, limit = args
    try:
        body = store.read(digest)
    except (FileNotFoundError, IntegrityError) as error:
        return {"source_unavailable": str(error)}, (), None
    seen = {"text": set(), "image": set()}
    with pymupdf.open(stream=body, filetype="pdf") as pdf:
        if pdf.needs_pass:
            raise ValueError("Cannot label an unopened encrypted PDF")
        selected, counts = _scan_pages(pdf, digest, sample_pages)
        counts["sampled_text_pages"] = len(selected)
        with open_region_ocr(body, digest, model_path=model, policy=policy) as reader:
            line_counts, rows = _unique_line_records(reader, pdf, digest, selected, limit, seen)
            counts.update(line_counts)
            return {"counts": dict(counts)}, rows, (reader.renderer_fingerprint, reader.engine_fingerprint)


def _linked_sets(pairs, key):
    return {value for item in pairs for value in item[key]}


def _check_leakage(pairs):
    partitions = {name: [item for item in pairs if item["partition"] == name]
                  for name in ("train", "holdout", "fixed_holdout")}
    train = partitions["train"]
    audit = {}
    for name in ("holdout", "fixed_holdout"):
        test = partitions[name]
        overlap = {key: sorted(_linked_sets(train, key) & _linked_sets(test, key))
                   for key in ("issuer_ids", "family_ids", "project_ids")}
        overlap.update({key: sorted({item[key] for item in train} & {item[key] for item in test})
                        for key in ("source_sha256", "component_sha256", "image_sha256", "text_sha256")})
        if any(overlap.values()):
            raise ValueError(f"OCR split leakage in {name}: {overlap}")
        audit[name] = overlap
    return audit


def _new_pair(locator, image, line, page, put):
    return {**locator, "physical_page": page, "bbox": image.clip, "text_bbox": line.bbox,
            "resource_table": line.resource_table, "image_sha256": put(image.png),
            "text_sha256": put(line.text.encode()), "pixel_witness": "pdf-painted-glyphs-and-crop-ink-v1"}


def _filtered_pairs(rows, seen, limit):
    chosen = []
    for page, line, image in rows:
        text = literal_text(line.text).casefold()
        digest = image.sha256
        if text in seen["text"] or digest in seen["image"]:
            continue
        seen["text"].add(text)
        seen["image"].add(digest)
        chosen.append((page, line, image))
        if len(chosen) == limit:
            break
    return chosen


def _build_pairs(provenance, groups, fixed, fixed_store, plan, store, model, policy, put, pool):
    locators = {digest: {"source_sha256": digest, "component_sha256": groups[digest][0],
                        **{key: item[key] for key in ("project_ids", "issuer_ids", "family_ids")}}
                for digest, item in provenance.items()}
    pairs = [{**locators[item["source_sha256"]], **item} for item in fixed]
    seen = {"text": {literal_text(fixed_store.read(item["text_sha256"]).decode()).casefold() for item in fixed},
            "image": {item["image_sha256"] for item in fixed}}
    entries = []
    work = []
    ordered = sorted(provenance, key=lambda digest: (groups[digest][1] != "holdout", digest))
    for digest in ordered:
        _, partition = groups[digest]
        locator = locators[digest]
        entry = {**locator, "partition": partition, "original_issuer_ids": provenance[digest]["original_issuer_ids"]}
        entries.append(entry)
        if partition == "fixed_family_excluded" or not locator["issuer_ids"]:
            entry["exclusion"] = "fixed-comparison-family" if locator["issuer_ids"] else "issuer-unresolved"
        else:
            work.append(entry)
    maximum = plan["lines_per_source"]
    jobs = [(store, row["source_sha256"], model, policy, plan["pages_per_source"], maximum * 2) for row in work]
    runtime = None
    for entry, (checks, rows, fingerprints) in zip(work, pool.map(_source_lines, jobs), strict=True):
        chosen = _filtered_pairs(rows, seen, maximum)
        entry.update(checks, selected_lines=len(chosen), removed_cross_source_repeats=len(rows) - len(chosen))
        runtime = fingerprints or runtime
        for page, line, image in chosen:
            pairs.append(_new_pair({**locators[entry["source_sha256"]], "partition": entry["partition"]},
                                   image, line, page, put))
    return entries, pairs, runtime


def build_ocr_corpus(*, source_cas, manifest_sha256, developers, fixed_manifest, fixed_cas,
                     policy_path, model, destination, pages_per_source=6, lines_per_source=16, workers=3):
    """Build offline pairs and a split ledger; no source acquisition or selection."""
    store, fixed_store = ContentStore(Path(source_cas)), ContentStore(Path(fixed_cas))
    manifest = json.loads(store.read(manifest_sha256))
    policy = load_region_ocr_policy(policy_path)
    legacy_sha, fixed, known_families = read_fixed_holdout(fixed_manifest, fixed_store)
    fixed_sources = {item["source_sha256"] for item in fixed}
    editions = _editions(manifest)
    if not fixed_sources.issubset(editions):
        raise ValueError("R85 fixed original is absent from the pinned PDF manifest")
    if pages_per_source < 2 or lines_per_source < 1 or workers < 1:
        raise ValueError("OCR sampling limits and workers must be positive")
    plan = {"pages_per_source": pages_per_source, "lines_per_source": lines_per_source, "schema": SCHEMA}
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=workers) as pool, _packed_store(destination / "ocr_corpus_objects.zip") as put:
        sources = sorted(editions)
        raw_keys = pool.map(_original_identifiers, ((store, digest) for digest in sources))
        provenance = {digest: _provenance(editions[digest], developers, known_families[digest], original)
                      for digest, original in zip(sources, raw_keys, strict=True)}
        groups = connected_source_partitions(provenance, fixed_sources)
        entries, pairs, runtime = _build_pairs(provenance, groups, fixed, fixed_store, plan, store, model, policy, put, pool)
        packed_manifest = {"schema": SCHEMA, "source_manifest_sha256": manifest_sha256,
                           "fixed_legacy_manifest_sha256": legacy_sha, "sampling": plan,
                           "ocr_preprocessing": {"policy_sha256": policy.sha256, "dpi": policy.dpi,
                                                 "renderer": policy.renderer, "runtime_fingerprints": runtime},
                           "source_population": entries, "pairs": pairs,
                           "counts": dict(Counter(item["partition"] for item in pairs)),
                           "resource_counts": dict(Counter(item["partition"] for item in pairs if item["resource_table"])),
                           "leakage": _check_leakage(pairs)}
        payload = (canonical_json(packed_manifest) + "\n").encode()
        put(payload)
    (destination / "ocr_corpus_manifest.json").write_bytes(payload)
    return {"manifest_sha256": sha256(payload).hexdigest(), "counts": packed_manifest["counts"],
            "resource_counts": packed_manifest["resource_counts"]}
