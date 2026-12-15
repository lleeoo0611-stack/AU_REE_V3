"""Frozen document questions. Answer generation has no access to the scoring key."""

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

from au_ree_v3.census_display_exports import as_json, digest
from au_ree_v3.native_table_discovery import discover_page_rows
from research.census_recovery import (
    binding_review,
    evidence_links,
    statement_review,
    resource_feedback,
    statement_panels,
)

VERSION = "document-understanding-v1"
FIXTURES = Path("tests/fixtures")
QUESTIONS = FIXTURES / "document_questions_v1.json"
GOLD = FIXTURES / "document_answers_v1.json"


def position(cell):
    return [cell["line"], cell["start_column"], cell["end_column"]] if cell else None


def probe_cell(query, doc, rows, patterns):
    page, line, col = query["page"], query["line"], query["column"]
    lines = doc.pages[page - 1].splitlines()
    quote = lines[line - 1]
    if query["kind"] == "row_only":
        # A counterfactual view excludes the surrounding title and headers.
        view = replace(doc, pages=(quote,), parse_cache=None)
        if not list(discover_page_rows(view, page=1, include_classified=True)):
            return dict.fromkeys(("structure", "semantic", "number", "entity"), "insufficient"), quote
        return {}, quote
    pairs = [
        (r, c)
        for r in rows
        if r["page"] == page and r["line"] == line
        for c in r["cells"]
        if c["value"]["start_column"] <= col <= c["value"]["end_column"]
    ]
    if len(pairs) != 1:
        return {}, quote
    row, cell = pairs[0]
    unit = cell["unit"]
    if hasattr(statement_review, "aligned_mass_unit"):
        unit, _ = statement_review.aligned_mass_unit(lines, row, cell)
    title = row["title"]
    if hasattr(statement_review, "local_caption"):
        title = statement_review.local_caption(lines, row)
    subjects = binding_review.named_subject(title, patterns)
    return dict(
        structure=[row["caption"], position(cell["header"]), position(cell["unit_label"])],
        number=[cell["value"]["text"], unit],
        location=position(cell["value"]),
        semantic=cell["role"],
        entity=subjects[0] if len(subjects) == 1 else "insufficient",
    ), quote


def source_items(project, h):
    rows = [v for cell in project["cells"].values() for v in cell["entries"]]
    return [r for r in rows + project["mre_details"] if r["evidence"].get("sha256") == h]


def usage(q, project):
    h, pid = q["sha256"], q["project"]
    rows = source_items(project, h)
    formal = [
        v
        for v in rows
        if "VERIFIED" in v.get("badges", []) and v.get("formal_key") == [pid, "contained_treo_kt"]
    ]
    if q["kind"] == "display":
        selected = [r for r in project["cells"]["mre_scope"]["entries"] if r["evidence"].get("sha256") == h]
        section = q["section"]
        # A scope can be declared in narrative. A numeric query must match its actual panel.
        if re.search(r"(?i)\b(?:ore reserve|comparison of)\b", section):
            selected = []
        elif re.match(r"(?i)^total\b", section):
            selected = [
                e for e in selected if section in e["evidence"]["quote"] or e["evidence"]["quote"] in section
            ]
        if hasattr(resource_feedback, "printed_class_conflict"):
            selected = [
                e
                for e in selected
                if not resource_feedback.printed_class_conflict(e["evidence"]["quote"], e.get("category"))
            ]
        return {"display": bool(selected)}, selected
    if q["kind"] == "R1":
        marked = [
            x
            for x in formal
            if x["origin"] == "FORMAL_SELECTION"
            and x["evidence"]["metadata"].get("r1_resource_selection_policy_sha256")
        ]
        return {"mcda": bool(marked)}, marked
    return {"formal": bool(formal)}, formal


def paired(q, project, survey, patterns, cutoff):
    """Check what the current reader proves. An unbound reference cannot assert equivalence."""
    h, orig = q["sha256"], q["original"]
    separate = statement_review.distinct_periods(
        survey, patterns, q["project"], (orig, q["original_page"]), (h, q["page"]), cutoff
    )
    if separate:
        return "different", separate
    rows = source_items(project, h)
    for r in rows:
        meta = r["evidence"].get("metadata", {})
        previous = meta.get("original_resource_release", {})
        if previous.get("sha256") == orig and r.get("statement_id") and meta.get("restatement_class_rows"):
            return "same", r["evidence"]["quote"]
    basis = project["cells"]["mi_treo_grade"].get("applicability_evidence") or {}
    try:
        from research.census_recovery.estimate_links import panel_conflicts, eligible_captures
    except ModuleNotFoundError as exc:
        if exc.name != "research.census_recovery.estimate_links":
            raise
        return "insufficient", None
    if basis.get("sha256") == orig and basis.get("category") == "INFERRED_ONLY":
        records = {h: dict(rows=native(survey.document(h)))}
        for row in panel_conflicts({"projects": [project]}, survey, records, patterns):
            if row["anchor"]["other"]["page"] == q["page"]:
                return "different", row["anchor"]["other"]["quote"]
    alias = patterns[q["project"]]
    originals = {
        e["temporal_decision"]["publication_date"]
        for e in eligible_captures(survey, orig, cutoff)
        if q["project"] in e["project_ids"] and e["temporal_decision"]["publication_date"]
    }
    if len(originals) == 1 and list(eligible_captures(survey, h, cutoff)):
        witness = evidence_links.titled_citation(
            survey.pages(orig), q["original_page"], survey.pages(h)[q["page"] - 1], alias, originals.pop()
        )
        if witness:
            return "same", witness
    return "insufficient", dict(transfer_allowed=False, checked_pages=[q["original_page"], q["page"]],
                                reason="no verified shared statement or disjoint classified periods")


def native(doc):
    rows = list(evidence_links.native_rows(doc))
    list(evidence_links.statements(rows, doc.pages, {}))
    return rows


def answer(questions, workspace, supplement=None):
    from descriptive_evidence import PROJECTS, names

    state, board, _, _, survey = statement_review.verified_inventory(workspace)
    if supplement is not None:
        survey = statement_review.ReferenceSurvey(survey, supplement, questions, board["cutoff"])
    projects = {p["project_id"]: p for p in board["projects"]}
    patterns = {k: names(k) for k in PROJECTS}
    documents, outputs = {}, {}
    for q in questions:
        doc = survey.document(q["sha256"])
        if doc is None or ("original" in q and survey.document(q["original"]) is None):
            outputs[q["id"]] = dict(answer={}, reason="missing source")
            continue
        if not 1 <= q["page"] <= len(doc.pages):
            raise ValueError("question refers to nonexistent page")
        if q["kind"] == "phrase":
            proof = doc.pages[q["page"] - 1].splitlines()[q["line"] - 1]
            if hasattr(resource_feedback, "percentage_role"):
                role = resource_feedback.percentage_role(proof, q["column"], q["width"])
            else:
                role = statement_panels.role(proof)
            prediction = dict(semantic=role)
        elif q["kind"] in ("native", "row_only"):
            if q["sha256"] not in documents:
                documents[q["sha256"]] = native(doc)
            prediction, proof = probe_cell(q, doc, documents[q["sha256"]], patterns)
        elif q["kind"] == "pair":
            original = survey.pages(q["original"])
            if not 1 <= q["original_page"] <= len(original):
                raise ValueError("nonexistent reference page")
            if not doc.pages[q["page"]-1].strip() or not original[q["original_page"]-1].strip():
                outputs[q["id"]] = dict(answer={}, reason="unreadable reference page")
                continue
            value, proof = paired(q, projects[q["project"]], survey, patterns, board["cutoff"])
            prediction = dict(edition=value)
        else:
            prediction, rows = usage(q, projects[q["project"]])
            proof = [(e["evidence"]["page"], e["evidence"]["locator"]) for e in rows]
        outputs[q["id"]] = dict(answer=prediction, proof=proof)
    from research.census_recovery.estimate_links import period_conflicts
    links = list(period_conflicts(
        ((q["project"], q["sha256"], q["original"]) for q in questions if q["kind"] == "pair"),
        survey, patterns, board["cutoff"]
    ))
    return dict(
        period_conflicts_without_page_hint=links,
        schema=VERSION,
        reader=digest(Path(statement_review.__file__).read_bytes()),
        questions=digest(as_json(questions)),
        candidate=state["candidate"],
        cutoff=board["cutoff"],
        outputs=outputs,
    )


def compare_number(prediction, expected, *, precise):
    actual = prediction.get("number")
    wanted = expected["number"]
    if not isinstance(wanted, list):
        return actual == wanted
    if not isinstance(actual, list) or len(actual) != 2 or actual[1] != wanted[1]:
        return False
    if precise:
        return actual[0] == wanted[0] and prediction.get("location") == expected["location"]
    try:
        return Decimal(actual[0].replace(",", "")) == Decimal(wanted[0].replace(",", ""))
    except (InvalidOperation, AttributeError):
        return False


def outcomes(prediction, expected):
    for name, wanted in expected.items():
        if name == "location":
            continue
        observed = prediction.get(name)
        if name == "number" and isinstance(wanted, list):
            for kind in ("number", "precise"):
                correct = compare_number(prediction, expected, precise=kind == "precise")
                yield kind, correct, observed, None
        else:
            positive = "same" if name == "edition" else (True if isinstance(wanted, bool) else None)
            yield name, observed == wanted, observed, positive


def score(questions, answers, truth):
    ids = {q["id"] for q in questions}
    if (
        len(ids) != len(questions)
        or ids != set(truth)
        or ids != set(answers["outputs"])
        or answers["schema"] != VERSION
        or answers["questions"] != digest(as_json(questions))
    ):
        raise ValueError("questions, predictions and answers must match one-to-one")
    partitions = {}
    totals = defaultdict(Counter)
    judged = {}
    for q in questions:
        for member in (q["group"], q["sha256"], q.get("original")):
            if member and partitions.setdefault(member, q["partition"]) != q["partition"]:
                raise ValueError("source or issuer crossed partitions")
        key = q["id"]
        oracle = truth[key]["expected"]
        predicted = answers["outputs"][key]["answer"]
        judged[key] = {}
        for name, correct, observed, positive in outcomes(predicted, oracle):
            wanted = oracle.get(name, oracle.get("number"))
            status = "correct" if correct else ("unanswered" if observed is None else "mismatch")
            if not correct and observed == "insufficient":
                status = "insufficient"
            if not correct and name == "entity" and observed not in (None, "insufficient"):
                status = "wrong project"
            if not correct and name in ("number", "precise") and observed and isinstance(wanted, list):
                status = "unit" if observed[1] != wanted[1] else "token or location"
            judged[key][name] = status
            groups = ["all", q["partition"]]
            if name == "number" and isinstance(wanted, list):
                groups.append("disclosed")
            if q["kind"] == "native":
                groups.append("native")
            if name == "semantic":
                groups.append("role " + str(wanted))
            for group in groups:
                d = totals[group + "." + name]
                d["n"] += 1
                d["correct"] += int(correct)
                d["unanswered"] += int(observed is None)
                d["insufficient"] += int(observed == "insufficient")
                if not correct:
                    d["errors"] += 1
                    d["error " + status] += 1
                if positive is not None:
                    d["tp"] += int(observed == positive and wanted == positive)
                    d["fp"] += int(observed == positive and wanted != positive)
                    d["fn"] += int(observed != positive and wanted == positive)
    for rec in totals.values():
        rec["accuracy"] = rec["correct"] / rec["n"]
        rec["error_rate"] = rec["errors"] / rec["n"]
        if "tp" in rec:
            for field, denom in (("precision", "fp"), ("recall", "fn")):
                n = rec["tp"] + rec[denom]
                rec[field] = rec["tp"] / n if n else None
    return dict(by_question=judged, scores=dict(totals), key_sha256=digest(as_json(truth)))


def differences(before, after):
    delta = defaultdict(Counter)
    for key, item in before["by_question"].items():
        for name, status in item.items():
            current = after["by_question"][key][name]
            delta[name]["fixed"] += int(status != "correct" and current == "correct")
            delta[name]["regressed"] += int(status == "correct" and current != "correct")
    return dict(delta)


def native_values(doc):
    for row in native(doc):
        pg = row["page"]
        lines = doc.pages[pg - 1].splitlines()
        for cell in row["cells"]:
            unit, _ = statement_review.aligned_mass_unit(lines, row, cell)
            if not unit:
                continue
            value = cell["value"]
            yield dict(
                page=pg,
                line=value["line"],
                column=value["start_column"],
                raw=value["text"],
                unit=unit,
                method="native",
                header=position(cell["unit_label"]),
            )


def discover(sources, workspace, *, native_only=False):
    """Scan complete PDFs with no page, project, role, number or location hints."""
    if not sources or sorted(set(sources)) != sources:
        raise ValueError("expected sorted unique source hashes")
    _, board, _, _, survey = statement_review.verified_inventory(workspace)
    results = {}
    for h in sources:
        doc = survey.document(h)
        if doc is None:
            results[h] = dict(pages=0, values=[], links=[])
            continue
        rows = list(native_values(doc))
        if not native_only:
            rows.extend(statement_panels.supplement_values(doc.pages, rows))
        links = [
            dict(page=g["inherited"]["page"], line=g["inherited"]["caption"], next_line=g["caption"])
            for g in evidence_links.grids(doc.pages)
            if g["inherited"]
        ]
        if not native_only:
            links.extend(statement_panels.page_links(doc.pages))
        results[h] = dict(pages=len(doc.pages), values=rows, links=links)
    return dict(
        schema="physical-unit-search-v1", sources=results, cutoff=board["cutoff"], native_only=native_only
    )


def grade_boundaries(submitted, labels):
    """Physical page pairs. Presence of a continuation never licenses unit inheritance."""
    if submitted["schema"] != "physical-unit-search-v1" or not labels:
        raise ValueError("missing boundary evaluation inputs")
    if {v["source"] for v in labels.values()} != set(submitted["sources"]):
        raise ValueError("different boundary inventory")
    judged = {}
    for key, row in labels.items():
        results = submitted["sources"][row["source"]]
        predicted = any(all(x[k] == row[k] for k in ("page", "line", "next_line")) for x in results["links"])
        if not results["pages"]:
            judged[key] = "missing"
        elif predicted:
            judged[key] = "tp" if row["expected"] else "fp"
        else:
            judged[key] = "fn" if row["expected"] else "tn"
    return dict(scores=Counter(judged.values()), by_question=judged, key_sha256=digest(as_json(labels)))


def grade_locations(submitted, labels):
    """Evaluate exact physical locations only. Other findings do not have negatives."""
    if submitted["schema"] != "physical-unit-search-v1":
        raise ValueError("different discovery protocol")
    expected = labels["expected"]
    if not expected or {c["source"] for c in expected.values()} != set(submitted["sources"]):
        raise ValueError("different question inventory")
    index = defaultdict(list)

    def key(h, row):
        return h, row["page"], row["line"], row["column"]

    if len({key(c["source"], c) for c in expected.values()}) != len(expected):
        raise ValueError("duplicate physical label")
    for source, result in submitted["sources"].items():
        for value in result["values"]:
            index[key(source, value)].append(value)
    judged, counts = {}, Counter()
    for card, item in expected.items():
        rows = index.pop(key(item["source"], item), [])
        if not rows:
            status = "missed"
        elif len(rows) != 1:
            status = "ambiguous"
        elif (rows[0]["raw"], rows[0]["unit"]) != (item["raw"], item["unit"]):
            status = "wrong value or unit"
        else:
            status = "correct"
        counts[status] += 1
        judged[card] = dict(status=status, readings=rows)
    return dict(
        scores=counts,
        n=len(expected),
        uncovered_predictions=sum(map(len, index.values())),
        recall=counts["correct"] / len(expected),
        by_question=judged,
        key_sha256=digest(as_json(labels)),
    )


def _visual_number(words, text, value):
    # Bind the submitted character offset to an ordinal in the *whole* number sequence.
    # Equal digits in the next column, line, or subtable must not receive credit.
    number = re.compile(r"(?<![\w.,])\d+(?:,\d{3})*(?:\.\d+)?(?![\w.,])")
    tag = value.get("category_token")
    start = text.find(tag) if tag else 0
    if start < 0:
        return None
    raw = list(number.finditer(text, start))
    ordinals = [j for j, m in enumerate(raw) if m.start() + 1 == value["column"] and m[0] == value["raw"]]
    if len(ordinals) != 1 or len(raw) < 2:
        return None
    matches = set()
    for target in words:
        if target[4] != value["raw"]:
            continue
        stripe = [w for w in words if abs(w[1] + w[3] - target[1] - target[3]) <= 5]
        labels = [w for w in stripe if tag and w[4].casefold() == tag.casefold() and w[2] <= target[0]]
        if tag and len(labels) != 1:
            continue
        left = labels[0][2] if tag else 0
        row = sorted((w for w in stripe if w[0] >= left and number.fullmatch(w[4])), key=lambda w: w[0])
        if [w[4] for w in row] == [m[0] for m in raw] and row[ordinals[0]] == target:
            matches.add(target)
    return matches.pop() if len(matches) == 1 else None


def check_visual_unit(words, text, value):
    """Independent PDF points, no Poppler header hint, expected value list or project policy."""
    target = _visual_number(words, text, value)
    if not target:
        return dict(status="unresolved row")

    def box(word):
        return [round(c, 2) for c in word[:4]]

    def offset(word):
        return (target[0] + target[2] - word[0] - word[2]) / 2, (
            target[1] + target[3] - word[1] - word[3]
        ) / 2

    result = dict(word_box=box(target))
    units = {"t", "Mt", "kt", "Kt", "%", "ppm", "g/t", "kg/t"}
    headers = []
    for w in words:
        dx, dy = offset(w)
        if abs(dx) > 12 or not 4 < dy < 110:
            continue
        if w[4].strip("()") in units:
            headers.append(w)
    if not headers:
        return dict(result, status="no aligned unit")
    if len(headers) != 1:
        return dict(result, status="competing headers", alternatives=[box(w) for w in headers])
    header = headers[0]
    gap = [w for w in words if 3 < offset(w)[1] < offset(header)[1] - 3]
    oxides = [w for w in gap if w[2] - w[0] > w[3] - w[1] and re.fullmatch(r"[A-Z][a-z]?\d*O\d+", w[4])]
    if any(re.match(r"(?i)^(?:table|figure|notes?):?$", w[4]) for w in gap) or any(
        a != b and abs(a[1] - b[1]) < 3 for a in oxides for b in oxides
    ):
        return dict(result, status="intervening section")
    # Compact panels can restart on the same page without a new caption. A
    # repeated classification heading invalidates a distant unit when the new
    # header itself contains a different unit. Keep both for error analysis.
    restart = [w for w in gap if w[4].casefold() in {"classification", "category"}]
    for label in restart:
        alternatives = [
            w
            for w in gap
            if abs(offset(w)[1] - offset(label)[1]) <= 3
            and w[4].strip("()") in units
            and w[4].strip("()") != header[4].strip("()")
        ]
        if alternatives:
            return dict(
                result,
                status="intervening section",
                heading=box(label),
                rejected_header=box(header),
                alternatives=[box(w) for w in alternatives],
            )
    # Reject a neighbouring column if the header is at least as close to its numeral.
    if any(
        w != target
        and abs(offset(w)[1]) < 2.5
        and re.fullmatch(r"[0-9,.]+", w[4])
        and abs(offset(w)[0] - offset(header)[0]) <= abs(offset(header)[0])
        for w in words
    ):
        return dict(result, status="competing columns")
    printed = header[4].strip("()").replace("Kt", "kt")
    return dict(
        result,
        status="supported" if printed == value["unit"] else "unit disagreement",
        printed=printed,
        unit_box=box(header),
    )


def audit_units(workspace, submitted):
    """Reopen every predicted position independently. This is a second read, not a gold label."""
    import pymupdf

    if submitted["schema"] != "physical-unit-search-v1":
        raise ValueError("different discovery protocol")
    _, board, index, _, survey = statement_review.verified_inventory(workspace)
    if board["cutoff"] != submitted["cutoff"] or not submitted["sources"].keys() <= index.keys():
        raise ValueError("different archive or cutoff")
    counts, reports = Counter(), {}
    for h, source in submitted["sources"].items():
        pages = survey.pages(h)
        checked, words = [], {}
        with pymupdf.open(stream=survey.cas.read(h), filetype="pdf") as pdf:
            if len(pdf) != len(pages) or len(pdf) != source["pages"]:
                raise ValueError("page counts differ")
            for value in source["values"]:
                pg, line = value["page"], value["line"]
                if pg < 1 or line < 1:
                    raise ValueError("invalid location")
                if pg not in words:
                    words[pg] = pdf[pg - 1].get_text("words")
                result = check_visual_unit(words[pg], pages[pg - 1].splitlines()[line - 1], value)
                counts[result["status"]] += 1
                checked.append(dict(reading=value, **result))
        reports[h] = checked
    return dict(
        schema="visual-unit-audit-v1",
        reader=pymupdf.VersionBind,
        counts=counts,
        input_sha256=digest(as_json(submitted)),
        sources=reports,
        projection_allowed=False,
    )


def write(path, result):
    with path.open("xb") as output:
        output.write(as_json(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--workspace", type=Path)
    mode.add_argument("--score", type=Path)
    parser.add_argument("--supplement", type=Path, help="Read-only CAS of pinned public captures")
    parser.add_argument("--side", choices=("before", "after"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sources", type=Path, help="List of source hashes for unprompted retrieval")
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--geometry-key", type=Path, help="Score physical positions after discovery")
    parser.add_argument("--boundary-key", type=Path, help="Score table continuation links")
    parser.add_argument("--audit-readings", type=Path, help="Recheck frozen predictions in PDF coordinates")
    opts = parser.parse_args()
    if opts.audit_readings:
        if not opts.workspace or opts.sources or opts.boundary_key or opts.geometry_key or opts.supplement:
            parser.error("The visual audit takes a workspace and previously frozen predictions only")
        write(opts.out, audit_units(opts.workspace, json.loads(opts.audit_readings.read_bytes())))
        raise SystemExit(0)
    if opts.boundary_key:
        if not opts.score or opts.geometry_key:
            parser.error("Select the boundary key and frozen predictions")
        write(
            opts.out,
            grade_boundaries(json.loads(opts.score.read_bytes()), json.loads(opts.boundary_key.read_bytes())),
        )
        raise SystemExit(0)
    if opts.sources:
        if not opts.workspace or opts.geometry_key or opts.supplement:
            parser.error("Source discovery takes a workspace without labels or supplemental files")
        write(
            opts.out,
            discover(json.loads(opts.sources.read_bytes()), opts.workspace, native_only=opts.native_only),
        )
        raise SystemExit(0)
    if opts.geometry_key:
        if not opts.score:
            parser.error("Specify the frozen predictions with --score")
        write(
            opts.out,
            grade_locations(json.loads(opts.score.read_bytes()), json.loads(opts.geometry_key.read_bytes())),
        )
        raise SystemExit(0)
    bank = json.loads(QUESTIONS.read_bytes())
    if opts.score:
        submitted = json.loads(opts.score.read_bytes())
        if opts.side:
            submitted = submitted["stage0"][opts.side]["answers"]
        write(opts.out, score(bank, submitted, json.loads(GOLD.read_bytes())))
    else:
        write(opts.out, answer(bank, opts.workspace, opts.supplement))
