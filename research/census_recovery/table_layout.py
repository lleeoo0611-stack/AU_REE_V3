"""Offline Docling TableFormer page packets. All text comes from original word IDs."""
from collections import defaultdict
from pathlib import Path
import json
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.sources import ContentStore
from research.census_recovery.document_ranking import verify_files
from research.census_recovery.layout_review import inputs

PIN = Path(__file__).with_name("tableformer.json")


def predictor(root, pin):
    import torch
    from docling_ibm_models.tableformer.data_management.tf_predictor import TFPredictor

    verify_files(root, pin)
    weights, = root.glob("tableformer_*.safetensors")
    if weights.name not in pin["files"]:
        raise ValueError("unexpected weights")
    config = json.loads((root / "tm_config.json").read_bytes())
    config["model"]["save_dir"] = str(root)
    config["predict"]["max_steps"] = 180
    torch.manual_seed(0)
    torch.use_deterministic_algorithms(True)
    return TFPredictor(config, device="cpu", num_threads=1)


def targets(ledger, index, controls):
    """Neighbor context cannot transfer the subject of a cue to another page."""
    pages = defaultdict(lambda: defaultdict(set))
    for cell in ledger:
        ev = cell["recheck"]["evidence"]
        if cell["column_id"] != "mre_scope" or ev["trace"]["gate"] != "page cue without bound value":
            continue
        for case in ev["scope_search"]["cases"]:
            h = case["sha256"]
            for n in case["pages"]:
                if not 1 <= n <= index[h]["pages"]:
                    raise ValueError("bad physical page")
                for k in range(max(1, n-1), min(index[h]["pages"], n+1)+1):
                    pages[h, k]["cue" if k == n else "neighbor"].add(cell["project_id"])
    for r in controls:
        pages[r["sha256"], r["page"]]["control"].add(r["id"])
    return {k: {role: sorted(v) for role,v in groups.items()} for k,groups in pages.items()}


def regions(page):
    """Prefer physical rules. For borderless tables require numeric columns in aligned text."""
    for strategy in ("lines", "text"):
        found = []
        for t in page.find_tables(strategy=strategy).tables:
            if t.row_count < 2 or t.col_count < 2:
                continue
            if strategy == "text":
                # Do not send whole prose pages produced by the text-grid fallback.
                rows = t.extract()
                if not any(sum(bool(re.fullmatch(r"[0-9,.%]+", (x or "").strip()))
                               for x in row) >= 2 for row in rows):
                    continue
            text = page.get_text(clip=t.bbox)
            if len(re.findall(r"\b\d+(?:\.\d+)?\b", text)) >= 3:
                found.append(list(t.bbox))
        if found:
            return strategy, found
    return "no numeric grid", []


def match_cells(prediction, tokens):
    """Reattach text only through unique, exact token geometry. Keep merged spans."""
    keys = defaultdict(list)
    for t in tokens:
        keys[t["text"], *t["bbox"].values()].append(t["id"])
    for c in prediction["tf_responses"]:
        ids = []
        for box in c["text_cell_bboxes"]:
            matches = keys.get((box["token"], *(box[k] for k in "ltrb")), [])
            if len(matches) == 1:
                ids.extend(matches)
        yield dict(row=c["start_row_offset_idx"], col=c["start_col_offset_idx"],
                   height=c["row_span"], width=c["col_span"], words=ids,
                   unmatched=len(c["text_cell_bboxes"])-len(ids))


def packet(page, model, cas):
    import numpy as np
    import pymupdf

    if page.rotation:
        page.set_rotation(0)
    factor = min(2.5, 2400/max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(factor, factor), colorspace=pymupdf.csRGB, alpha=False)
    tokens = [dict(id=j, text=w[4], bbox=dict(zip("ltrb", [factor*x for x in w[:4]])))
              for j,w in enumerate(page.get_text("words", sort=True))]
    raster = dict(width=pix.width, height=pix.height, tokens=tokens,
                  image=np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3))
    strategy, boxes = regions(page) if tokens else ("no native tokens", [])
    tables = []
    for box in boxes:
        pixels = [factor*x for x in box]
        try:
            result, = model.multi_table_predict(raster, [pixels.copy()])
            if max(result["predict_details"][k] for k in ("num_rows", "num_cols")) > 179:
                raise ValueError("table outside budget")
            cells = list(match_cells(result, tokens))
            tables.append(dict(box=pixels, cells=cells))
        except (ValueError, RuntimeError, IndexError, KeyError, ZeroDivisionError) as exc:
            tables.append(dict(box=pixels, cells=[], error=type(exc).__name__))
    return dict(png=cas.put(pix.tobytes("png")), scale=factor, words=tokens, tables=tables, strategy=strategy)


def build(workspace, models, out, controls=False, shard=0, workers=1):
    import pymupdf
    from importlib.metadata import version

    store, _, index, rows = inputs(workspace)
    state = json.loads((workspace/"current.json").read_bytes())
    ledger = json.loads(store.read(json.loads(store.read(state["balance"]))["ledger"]))
    pages = targets(ledger, index, rows if controls else [])
    pin = json.loads(PIN.read_bytes())
    model = predictor(models, pin)
    cas = ContentStore(out)
    out.mkdir(exist_ok=True, parents=True)
    runtime = {k:version(k) for k in ("docling-ibm-models", "torch", "torchvision", "pymupdf","numpy")}
    recipe = dict(code=digest(Path(__file__).read_bytes()), model=pin, runtime=runtime)
    manifest = []
    for h in sorted({h for h,n in pages})[shard::workers]:
        with pymupdf.open(stream=store.read(h), filetype="pdf") as pdf:
            for n in sorted(n for key,n in pages if key == h):
                key = dict(source=h, page=n, recipe=digest(as_json(recipe)))
                slot = out / digest(as_json(key))
                if slot.exists():
                    ref = slot.read_text()
                    item = json.loads(cas.read(ref))
                    if item["key"] != key:
                        raise ValueError("page cache mismatch")
                    cas.read(item["png"])
                else:
                    item = dict(key=key, **packet(pdf[n-1], model, cas))
                    ref = cas.put(as_json(item))
                    slot.write_text(ref)
                manifest.append(dict(**key, packet=ref, routes=pages[h,n]))
        print(len(manifest), len(pages), flush=True)
    return dict(base=state["candidate"], recipe=recipe, pages=manifest)
