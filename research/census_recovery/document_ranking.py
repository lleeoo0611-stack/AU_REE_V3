"""Optional, offline page retrieval evaluation. A rank is never an observation."""

from collections import defaultdict
from hashlib import sha256
import json
import re
import sqlite3
from contextlib import closing

QUERIES = {
    "deposit_type": "geology deposit type mineralisation host rocks exploration model",
    "development_stage": "project development progress exploration drilling stage",
    "mre_scope": "mineral resource estimate total JORC table",
    "mi_treo_grade": "measured indicated TREO grade tonnes resource table",
    "inf_ore_mt": "inferred mineral resource tonnes Mt table",
    "latest_study": "feasibility study results completed scoping study DFS PFS",
    "product": "product processing flowsheet produce concentrate carbonate",
    "forecast_annual_output": "annual production forecast per annum tpa life of mine",
}


def anchors(board, pages, width=6):
    """Keep the first prior entry and stable same-document distractors, without reading its value."""
    for project in board["projects"]:
        for field, query in QUERIES.items():
            items = project["cells"][field]["entries"]
            if not items:
                continue
            proof = items[0]["evidence"]
            h, n = proof["sha256"], proof.get("page")
            if not n or not 1 <= n <= pages.get(h, 0) or pages[h] < 2:
                continue
            ordered = sorted(range(1, pages[h]+1), key=lambda i: sha256(f"{h}/{i}".encode()).digest())
            pool = [i for i in ordered if i != n][:width-1] + [n]
            yield dict(project=project["project_id"], field=field, sha256=h, page=n,
                       pages=sorted(pool), query=project["name"].split(" — ")[0]+" "+query)


def lexical(query, texts):
    terms = sorted(set(re.findall(r"[a-z0-9]+", query.lower())))
    scores = [0.0] * len(texts)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE pages USING fts5(body)")
        db.executemany("INSERT INTO pages VALUES (?)", ((s,) for s in texts))
        for i, score in db.execute("SELECT rowid, bm25(pages) FROM pages WHERE pages MATCH ?", (" OR ".join(terms),)):
            scores[i-1] = -score
    return scores


def ranks(scores):
    """Average tied positions, including an all-empty page pool."""
    return [1 + sum(s > x for s in scores) + (scores.count(x)-1)/2 for x in scores]


def fusion(*groups):
    return [sum(1/(60+i) for i in col) for col in zip(*(ranks(g) for g in groups), strict=True)]


def session(model_root, pin):
    """Validate the local model bundle before ONNX construction. No remote model code."""
    import onnxruntime as rt

    root = model_root / pin["model"].split("/")[-1]
    verify_files(root, pin)
    weights, = [f for f in pin["files"] if f.endswith(".onnx")]
    settings = rt.SessionOptions()
    settings.intra_op_num_threads = settings.inter_op_num_threads = 1
    return root, rt.InferenceSession(str(root / weights), settings, providers=["CPUExecutionProvider"])


def unit(vectors):
    import numpy as np
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def embed(texts, root, pin):
    """Frozen encoders, attention-masked mean pooling, no training on the benchmark."""
    import numpy as np
    from tokenizers import Tokenizer

    folder, model = session(root, pin)
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding()
    batches = []
    for start in range(0, len(texts), 12):
        data = tokenizer.encode_batch(texts[start:start+12])
        mask = np.array([v.attention_mask for v in data], dtype=np.int64)
        inputs = dict(input_ids=np.array([v.ids for v in data], dtype=np.int64),
                      attention_mask=mask, token_type_ids=np.zeros_like(mask))
        states = model.run(None, inputs)[0]
        batches.append(unit((states * mask[:, :, None]).sum(axis=1)))
    return np.vstack(batches)


def page_vectors(pages, root, pin):
    """LayoutLMv3 page features use native OCR-free words, normalized boxes and the same page image."""
    import numpy as np
    from PIL import Image
    from tokenizers import ByteLevelBPETokenizer

    folder, model = session(root, pin)
    tokenizer = ByteLevelBPETokenizer(str(folder / "vocab.json"), str(folder / "merges.txt"), add_prefix_space=True)
    features = {}
    for key, pg in pages:
        pix = pg.get_pixmap(matrix=matrix(pg, 224), alpha=False, colorspace="rgb")
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).resize((224, 224), Image.Resampling.BILINEAR)
        pixels = (np.asarray(image, dtype=np.float32)/127.5 - 1).transpose(2, 0, 1)[None]
        ids, boxes = [tokenizer.token_to_id("<s>")], [[0]*4]
        for word in pg.get_text("words", sort=True)[:192]:
            tokens = tokenizer.encode(word[4]).ids
            if len(ids)+len(tokens)>191:
                break
            rect = rotated_rect(pg, word)
            ids.extend(tokens)
            boxes.extend([rect]*len(tokens))
        ids.append(tokenizer.token_to_id("</s>"))
        boxes.append([0]*4)
        text = np.array([ids], dtype=np.int64)
        result = model.run(None, dict(input_ids=text, bbox=np.array([boxes], dtype=np.int64),
                                     attention_mask=np.ones_like(text), pixel_values=pixels))[0]
        features[key] = unit(result[0, :len(ids)].mean(axis=0))
    return features


def matrix(page, width):
    import pymupdf
    return pymupdf.Matrix(width/page.rect.width, width/page.rect.height)


def rotated_rect(pg, word):
    import pymupdf
    rect = pymupdf.Rect(word[:4]) * pg.rotation_matrix
    size = (pg.rect.width, pg.rect.height)*2
    return [max(0, min(1000, int(1000*x/m))) for x,m in zip(rect, size, strict=True)]


def encoded_ranks(cases, text, vector):
    for c in cases:
        choices = [text[c["sha256"], n] for n in c["pages"]]
        i = c["pages"].index(c["page"])
        sparse = lexical(c["query"], choices)
        scores = {"bm25": sparse}
        for k, bank in vector.items():
            dense = [float(bank[c["query"]] @ bank[v]) for v in choices]
            scores[k] = dense
            scores[k+"+bm25"] = fusion(sparse, dense)
        yield dict(c, ranks={k:ranks(v)[i] for k,v in scores.items()})


def layout_ranks(cases, vectors):
    """Leave both project and SHA out of nearest-field prototypes. No tuning."""
    import numpy as np
    for c in cases:
        refs = {(r["sha256"], r["page"]) for r in cases if r["field"]==c["field"]
                and r["sha256"]!=c["sha256"] and r["project"]!=c["project"]}
        if not refs:
            continue
        prototype = unit(np.mean([vectors[k] for k in sorted(refs)], axis=0))
        scores = [float(prototype @ vectors[c["sha256"], n]) for n in c["pages"]]
        yield dict(c, references=len(refs), ranks={"layout":ranks(scores)[c["pages"].index(c["page"])]})


def pages_for(store, keys):
    import pymupdf
    by_sha = defaultdict(set)
    for h, n in keys:
        by_sha[h].add(n)
    for h in sorted(by_sha):
        with pymupdf.open(stream=store.read(h), filetype="pdf") as doc:
            for n in sorted(by_sha[h]):
                yield (h,n), doc[n-1]


def run_benchmark(board, sizes, store, models, pins, out):
    import time
    cases = list(anchors(board, sizes))
    pool = {(c["sha256"], n) for c in cases for n in c["pages"]}
    start = time.monotonic()
    text = {key: " ".join(pg.get_text(sort=True).split()) for key,pg in pages_for(store, pool)}
    words = sorted(set(text.values()) | {c["query"] for c in cases})
    wall, bank = {"pages": time.monotonic()-start}, {}
    for k in ("minilm","scibert"):
        start = time.monotonic()
        bank[k] = dict(zip(words, embed(words, models, pins[k]), strict=True))
        wall[k] = time.monotonic()-start
        print(k, wall[k], flush=True)
    result = dict(cases=list(encoded_ranks(cases, text, bank)), wall=wall, pages=len(pool))
    out.write_text(json.dumps(result))
    start = time.monotonic()
    pairs = list(anchors(board, sizes, 2))
    keys = {(c["sha256"], n) for c in pairs for n in c["pages"]}
    features = page_vectors(pages_for(store, keys), models, pins["layout"])
    result["pairs"] = list(layout_ranks(pairs, features))
    wall["layout"] = time.monotonic()-start
    out.write_text(json.dumps(result))


def segments(raw):
    tokens = raw.split()
    return [" ".join(tokens[i:i+64]) for i in range(0, max(1, len(tokens)-16), 48)]


def compare_context(result, store, root, pins):
    """Audit truncation bias with overlapping passages. The ranker does not add display facts."""
    import time
    start = time.monotonic()
    cases = result["cases"]
    keys = {(c["sha256"], n) for c in cases for n in c["pages"]}
    text = {k: " ".join(pg.get_text(sort=True).split()) for k, pg in pages_for(store, keys)}
    for c in result["pairs"]:
        choices = [text[c["sha256"], n] for n in c["pages"]]
        c["ranks"]["bm25"] = ranks(lexical(c["query"], choices))[c["pages"].index(c["page"])]
    chunks = {k: segments(raw) for k, raw in text.items()}
    words = sorted({s for passages in chunks.values() for s in passages} | {v["query"] for v in cases})
    bank = dict(zip(words, embed(words, root, pins["minilm"]), strict=True))
    for c in cases:
        pages = [(c["sha256"], n) for n in c["pages"]]
        i = c["pages"].index(c["page"])
        query = bank[c["query"]]
        sparse = lexical(c["query"], [text[k] for k in pages])
        dense = [max(float(query @ bank[phrase]) for phrase in chunks[k]) for k in pages]
        c["ranks"]["minilm_passages"] = ranks(dense)[i]
        c["ranks"]["minilm_passages+bm25"] = ranks(fusion(sparse, dense))[i]
    route_by_field(cases)
    result["passages"] = sum(map(len, chunks.values()))
    result["wall"]["passages"] = time.monotonic()-start
    return result


def route_by_field(cases):
    """Exploratory field selection with connected project/document groups held out.

    Reviewers can prioritize a page. Neither the ranking nor the winning method is evidence.
    No target rank participates in choosing its own method.
    """
    groups = {}
    for row in cases:
        project, source = "project:"+row["project"], "sha256:"+row["sha256"]
        merged = groups.get(project, {project}) | groups.get(source, {source})
        for member in merged:
            groups[member] = merged
    for item in cases:
        held = groups["project:"+item["project"]]
        reference = [r for r in cases if not r.get("unseen") and r["field"] == item["field"]
                     and "project:"+r["project"] not in held]
        def hits(method):
            return sum(r["ranks"][method] == 1 for r in reference)
        method = "minilm_passages" if hits("minilm_passages") > hits("bm25") else "bm25"
        item["reader"] = dict(method=method, holdout=min(held), references=len(reference))
        item["ranks"]["field_routed"] = item["ranks"][method]


def test_new_pages(prior, delta, store, board, index, models, pins):
    """Known source, unknown page. Rank every page, excluding all new additions from fitting."""
    import time
    start = time.monotonic()
    projects = {p["project_id"]: p["name"].split(" — ")[0] for p in board["projects"]}
    trials = []
    for item in delta["additions"]:
        k, field, e = item["project_id"], item["column_id"], item["entry"]["evidence"]
        if field not in QUERIES:
            raise ValueError("unregistered retrieval task")
        h = e["sha256"]
        trials.append(dict(project=k, field=field, sha256=h, pages=list(range(1, index[h]["pages"]+1)),
                           query=projects[k]+" "+QUERIES[field], unseen=True))
    keys = {(v["sha256"], n) for v in trials for n in v["pages"]}
    texts = {k: " ".join(pg.get_text(sort=True).split()) for k, pg in pages_for(store, keys)}
    passages = {k: segments(raw) for k, raw in texts.items()}
    words = sorted({s for group in passages.values() for s in group} | {v["query"] for v in trials})
    if not trials:
        return {"trials": []}
    vectors = dict(zip(words, embed(words, models, pins["minilm"]), strict=True))
    for task, change in zip(trials, delta["additions"], strict=True):
        query = task["query"]
        choices = [(task["sha256"], n) for n in task["pages"]]
        scores = lexical(query, [texts[k] for k in choices])
        semantic = [max(float(vectors[query] @ vectors[s]) for s in passages[k]) for k in choices]
        task["page"] = change["entry"]["evidence"]["page"]
        i = task["pages"].index(task["page"])
        task["ranks"] = dict(bm25=ranks(scores)[i], minilm_passages=ranks(semantic)[i])
    route_by_field([*prior, *trials])
    return dict(trials=trials, pages=len(keys), seconds=time.monotonic()-start)


def verify_files(root, pin):
    for filename, (size, expected) in pin["files"].items():
        path = root / filename
        if path.is_symlink() or path.stat().st_size != size or sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("model bundle digest mismatch")
