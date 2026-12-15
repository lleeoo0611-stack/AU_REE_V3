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
    return "insufficient", None


def native(doc):
    rows = list(evidence_links.native_rows(doc))
    list(evidence_links.statements(rows, doc.pages, {}))
    return rows


def answer(questions, workspace):
    from descriptive_evidence import PROJECTS, names

    state, board, _, _, survey = statement_review.verified_inventory(workspace)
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
            value, proof = paired(q, projects[q["project"]], survey, patterns, board["cutoff"])
            prediction = dict(edition=value)
        else:
            prediction, rows = usage(q, projects[q["project"]])
            proof = [(e["evidence"]["page"], e["evidence"]["locator"]) for e in rows]
        outputs[q["id"]] = dict(answer=prediction, proof=proof)
    return dict(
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


def write(path, result):
    with path.open("xb") as output:
        output.write(as_json(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--workspace", type=Path)
    mode.add_argument("--score", type=Path)
    parser.add_argument("--side", choices=("before", "after"))
    parser.add_argument("--out", type=Path, required=True)
    opts = parser.parse_args()
    bank = json.loads(QUESTIONS.read_bytes())
    if opts.score:
        submitted = json.loads(opts.score.read_bytes())
        if opts.side:
            submitted = submitted["stage0"][opts.side]["answers"]
        write(opts.out, score(bank, submitted, json.loads(GOLD.read_bytes())))
    else:
        write(opts.out, answer(bank, opts.workspace))
