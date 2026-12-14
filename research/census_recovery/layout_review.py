"""Replay physical rows and empty text layers independently of display selection."""

from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re
import time

from research.census_recovery.document_ranking import pages_for

NUMBER = re.compile(r"(?<![A-Za-z0-9.])\d+(?:,\d{3})*(?:\.\d+)?(?![.\d])")


def numbers(text):
    return [x.replace(",", "") for x in NUMBER.findall(text)]


def matches(values, lines):
    """Require all printed numeric tokens in order in one band. Do not infer a column role."""
    for line in lines:
        row = numbers(line)
        if any(row[i:i+len(values)] == values for i in range(len(row)-len(values)+1)):
            return True
    return False


def bands(words):
    """Group word centers within half the smaller height, never join adjacent lines transitively."""
    lines = []
    for x,y,h,t in sorted(words, key=lambda w:(w[1],w[0])):
        if not lines or y-lines[-1][0] > min(h,lines[-1][1])*.48:
            lines.append((y,h,[]))
        lines[-1][2].append((x,t))
    return [" ".join(s for _,s in sorted(group)) for _,_,group in lines]


def docling_words(page):
    for c in page.word_cells:
        box = c.rect
        yield box.r_x0, -(box.r_y0+box.r_y2)/2, abs(box.r_y2-box.r_y0), c.text


def layout_rows(store, rows):
    from docling_parse.pdf_parser import DoclingPdfParser

    parser = DoclingPdfParser()
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[r["sha256"]][r["page"]].append(r)
    for h, pages in sorted(groups.items()):
        doc = parser.load(BytesIO(store.read(h)))
        try:
            for n, entries in sorted(pages.items()):
                lines = bands(docling_words(doc.get_page(page_no=n)))
                for r in entries:
                    values = [v["value"].replace(",", "") for v in r["tokens"]]
                    yield dict(id=r["id"], sha256=h, page=n, project=r["project"], subjects=r["subjects"],
                               row=r["keys"]["row"], numbers=len(values), aligned=bool(values) and matches(values, lines))
        finally:
            doc.unload()


def recognize(engine, page):
    import numpy as np
    import pymupdf

    factor = min(2, 1450 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(factor, factor), colorspace=pymupdf.csRGB, alpha=False)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    data, _ = engine(image[:,:,::-1].copy())
    return [dict(text=text, confidence=float(score), polygon=box) for box,text,score in data or []]


def visual_lines(hits):
    return bands((b[0][0], (b[0][1]+b[2][1])/2, abs(b[0][1]-b[2][1]), x["text"])
                 for x in hits for b in [x["polygon"]])


def scan_context(hits):
    """OCR often drops word boundaries. A compact hit on a roadmap stays a document lead."""
    text = re.sub("[^a-z0-9]+", "", "".join(box["text"].lower() for box in hits))
    key = re.search("mineralresource|jorc|inferred|indicated", text)
    element = re.search("treo|rareearth|reograde", text)
    return dict(compact_cue=bool(key and element),
                prospective_headline=bool(re.search("upcomingmilestones|plannedactivities|nextsteps", text[:160])))


def screen(hits, aliases):
    """A cue only routes a page. It cannot establish column meaning or ownership."""
    from research.census_recovery.passage_relations import locate
    lines = visual_lines(hits)
    text = " ".join(lines)
    named = sorted(i for i, pattern in aliases.items() if pattern.search(text))
    count = sum(len(list(locate(text, aliases[i], {"deposit_type", "product"}))) for i in named)
    mass = sum(bool(re.search(r"(?i)\b(?:measured|inferred|indicated|total)\b", line)
                    and re.search(r"(?i)\d\s*(?:Mt|kt|tonnes|t)\b", line)
                    and re.search(r"(?i)\d\s*(?:%|ppm)", line)) for line in lines)
    return dict(registered_names=named, quote_candidates=count, mass_grade_lines=mass)


def ocr_review(store, index, rows, pins, folder):
    """Compare a SHA-ordered positive control and all empty pages. Never emit measurements."""
    import cv2
    import rapidocr_onnxruntime as rapid

    for filename, digest in pins.items():
        path = Path(rapid.__file__).parent / "models" / filename
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("OCR bundle digest mismatch")
    cv2.setNumThreads(1)
    engine = rapid.RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
    empty = {(h,n) for h, meta in index.items() for n in meta["roles"].get("empty", [])}
    controls = defaultdict(list)
    for r in rows:
        controls[r["sha256"],r["page"]].append(r)
    frozen = set(sorted(controls)[:24])
    for (h,n),page in pages_for(store, frozen | empty):
        path = folder/f"{h}-{n}.json"
        hits = recognize(engine, page)
        # Record the image origin, not just a count of OCR words.
        payload = json.dumps(hits, ensure_ascii=False, sort_keys=True).encode()
        path.write_bytes(payload)
        text = " ".join(x["text"] for x in hits)
        lines = visual_lines(hits)
        tested = [[t["value"].replace(",", "") for t in r["tokens"]] for r in controls[h,n]]
        yield dict(sha256=h, page=n, empty=(h,n) in empty, boxes=len(hits), digits=len(numbers(text)),
                   text_sha256=sha256(payload).hexdigest(), controls=len(tested),
                   matched=sum(bool(v) and matches(v,lines) for v in tested),
                   resource_cue=bool(re.search(r"(?i)mineral resource|\b(?:JORC|inferred|indicated)\b",text)
                                     and re.search(r"(?i)\b(?:TREO|REO|rare earth)",text)))


def run_review(store, index, rows, folder, pins):
    start = time.monotonic()
    folder.mkdir(exist_ok=True)
    aligned = list(layout_rows(store, rows))
    data = dict(rows=aligned, seconds=time.monotonic()-start)
    (folder/"layout.json").write_text(json.dumps(data))
    print(len(aligned), Counter(x["aligned"] for x in aligned), data["seconds"], flush=True)
    start = time.monotonic()
    with (folder/"ocr.jsonl").open("w") as stream:
        for item in ocr_review(store, index, rows, pins, folder):
            print(json.dumps(item), file=stream, flush=True)
    print("ocr", time.monotonic()-start, flush=True)


def typography(text):
    """Docling folds typeset quotes and en dashes. Never delete units, signs or decimal separators."""
    return text.translate(str.maketrans("‘’“”–", "\x27\x27\x22\x22-"))


def corroborate(store, delta):
    """Separate parser check. Compare a complete quotation, keep strict and typography comparisons separate."""
    from docling_parse.pdf_parser import DoclingPdfParser

    parser = DoclingPdfParser()
    for change in delta["additions"]:
        entry = change["entry"]
        evidence = entry["evidence"]
        sha, n = evidence["sha256"], evidence["page"]
        doc = parser.load(BytesIO(store.read(sha)))
        try:
            page = doc.get_page(page_no=n)
            text = "".join("".join(c.text.split()) for c in page.word_cells)
            quote = "".join(evidence["quote"].split())
            yield dict(project=change["project_id"], field=change["column_id"], sha256=sha,
                       page=n, quote_sha256=sha256(evidence["quote"].encode()).hexdigest(),
                       strict_matches=text.count(quote) if quote else 0,
                       matches=typography(text).count(typography(quote)) if quote else 0,
                       page_text_sha256=sha256(text.encode()).hexdigest())
        finally:
            doc.unload()


def inputs(workspace):
    import gzip
    from au_ree_v3.census_display_exports import as_json, digest
    from au_ree_v3.sources import ContentStore

    state = json.loads((workspace/"current.json").read_bytes())
    store = ContentStore(workspace/"cas")
    corpus = json.loads(store.read(state["inputs"]))
    index = {}
    for key, ref in corpus["checkpoints"]["index"].items():
        checkpoint = json.loads(store.read(ref))
        if checkpoint["kind"] != "index" or checkpoint["key"] != key:
            raise ValueError("mismatched index")
        item = checkpoint["result"]
        index[item["sha256"]] = item
    ledger = corpus["reconstruction"]["preselection"]["ledger"]
    rows = json.loads(gzip.decompress(store.read(ledger)))
    root = workspace/"generations"/state["candidate"]
    board_path, = root.glob("census_candidate_r*.json.gz")
    board = json.loads(gzip.decompress(board_path.read_bytes()))
    proof = json.loads(gzip.decompress(board_path.with_name(
        board_path.name.replace("census_candidate_", "census_evidence_")).read_bytes()))
    candidate = board.pop("candidate_id")
    if not (candidate == state["candidate"] == proof.pop("candidate_id")
            == digest(as_json(dict(display=board, proof=proof)))):
        raise ValueError("unbound candidate")
    return store, board, index, [r for r in rows if r.get("issue") == "PROJECT_SCOPE_UNBOUND"]


def check_scans(workspace, store, folder):
    """Recompute routing signals from saved OCR, without re-running an encoder or trusting a score."""
    from descriptive_evidence import names

    state = json.loads((workspace/"current.json").read_bytes())
    corpus = json.loads(store.read(state["inputs"]))
    editions = json.loads(store.read(corpus["editions"]))
    registered = {e["sha256"]: e["project_ids"] for e in editions}
    with (folder/"ocr.jsonl").open() as handle:
        for line in handle:
            row = json.loads(line)
            h, n = row["sha256"], row["page"]
            if h not in registered or type(n) is not int or n < 1:
                raise ValueError("unknown scan")
            raw = (folder/f"{h}-{n}.json").read_bytes()
            if sha256(raw).hexdigest() != row["text_sha256"]:
                raise ValueError("unbound scan")
            hits = json.loads(raw)
            yield dict(row, **scan_context(hits), **screen(hits, {i: names(i) for i in registered[h]}))


def main():
    import argparse
    import gzip
    from research.census_recovery.document_ranking import compare_context, run_benchmark

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--models", type=Path, help="Enable the three offline encoder trials")
    parser.add_argument("--physical", action="store_true", help="Docling rows and RapidOCR empty pages")
    parser.add_argument("--delta", type=Path, help="Check original quotes of a new display delta")
    args = parser.parse_args()
    if not (args.models or args.physical or args.delta):
        parser.error("select a trial")
    store, board, index, rows = inputs(args.workspace)
    pins = json.loads(Path(__file__).with_name("reader_models.json").read_bytes())
    args.out.mkdir(parents=True, exist_ok=False)
    if args.physical:
        run_review(store, index, rows, args.out, pins["ppocr"])
        (args.out/"ocr-all.json").write_text(json.dumps(list(check_scans(args.workspace, store, args.out))))
    if args.models:
        sizes = {h: meta["pages"] for h, meta in index.items()}
        path = args.out/"results.json"
        run_benchmark(board, sizes, store, args.models, pins, path)
        result = compare_context(json.loads(path.read_bytes()), store, args.models, pins)
        (args.out/"comparison.json").write_text(json.dumps(result))
    if args.delta:
        delta = json.loads(gzip.decompress(args.delta.read_bytes()))
        if delta["parent_candidate_id"] != json.loads((args.workspace/"current.json").read_bytes())["candidate"]:
            raise ValueError("unexpected delta parent")
        if args.models:
            from research.census_recovery.document_ranking import test_new_pages
            trial = test_new_pages(result["cases"], delta, store, board, index, args.models, pins)
            (args.out/"new_pages.json").write_text(json.dumps(trial))
        review = list(corroborate(store, delta))
        (args.out/"confirm.json").write_text(json.dumps(review))
        if any(row["matches"] != 1 for row in review):
            raise ValueError("unconfirmed quotation")


if __name__ == "__main__":
    main()
