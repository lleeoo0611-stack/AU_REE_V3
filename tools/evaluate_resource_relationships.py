"""Evaluate original-table relationships on the fixed PR69 review positions."""

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from subprocess import run
import unicodedata


ORACLE = "resource-statement-relationship-gold-v1"
RELATIONSHIPS = "resource-statement-review-v1"
SCHEMA = "resource-statement-relationship-evaluation-v1"
DEFAULT_ORACLE = Path(__file__).resolve().parents[1] / "tests/fixtures/resource_statement_relationship_gold_v1.json"
_LOCATOR = re.compile(r"PDF page (\d+), lines? (\d+)(?:-(\d+))?(?:, columns (\d+)-(\d+))?")
_CATEGORIES = {
    "INFERRED_ONLY": "Inferred",
    "INDICATED_INFERRED_TOTAL": "Indicated + Inferred",
    "MEASURED_INDICATED_INFERRED_TOTAL": "Measured + Indicated + Inferred",
}


def _lines(locator):
    return {(int(match[1]), line) for match in _LOCATOR.finditer(locator or "")
            for line in range(int(match[2]), int(match[3] or match[2]) + 1)}


def _sha(value):
    return sha256(value).hexdigest()


def _text(value):
    return " ".join((value or "").split())


def _source_lines(objects, source, page):
    result = run(["pdftotext", "-f", str(page), "-l", str(page), "-layout", str(objects / source), "-"],
                 check=True, capture_output=True)
    return result.stdout.decode().split("\f", 1)[0].splitlines()


def _verify_span(card, label, text, page_lines):
    match = _LOCATOR.fullmatch(card[f"{label}_locator"])
    if match is None or int(match[1]) != card["physical_page"] or not match[4]:
        raise ValueError(f"Malformed frozen source span for {card['card_id']}")
    line, begin, end = (int(match[index]) for index in (2, 4, 5))
    native = page_lines[line - 1][begin - 1:end]
    if native != text:
        raise ValueError(f"Source span differs from the reviewed quote for {card['card_id']}")


def verify_sources(oracle, objects):
    """Verify native quotes and statement evidence without the extraction engine."""
    source_status, pages = {}, {}

    def load(source, page):
        address = source, page
        if address not in pages:
            pages[address] = _source_lines(objects, source, page)
        return pages[address]

    for row in oracle["statements"].values():
        source, page = row["source_sha256"], row["physical_page"]
        if source not in source_status:
            path = objects / source
            if not path.is_file():
                source_status[source] = "BLOCKED"
            else:
                with path.open("rb") as data:
                    if file_digest(data, "sha256").hexdigest() != source:
                        raise ValueError(f"CAS SHA differs for {source}")
                source_status[source] = "PASS"
        if source_status[source] != "PASS":
            continue
        lines = load(source, page)
        cutoff = row["cutoff"]
        date = row["estimate_date"]
        anchors = set(row["table_lines"] + row["scope"]["lines"] + row["category_lines"] +
                      date.get("lines", []) + [row["row_line"]])
        if bridge := date.get("bridge"):
            proof = load(source, bridge["physical_page"])
            checksum = _sha("\n".join(proof[line - 1] for line in bridge["lines"]).encode())
            if checksum != bridge["anchor_sha256"]:
                raise ValueError(f"Companion effective-date connection differs for {source}")
        if cutoff.get("physical_page", page) == page:
            anchors.update(cutoff["lines"])
        else:
            proof = load(source, cutoff["physical_page"])
            checksum = _sha("\n".join(proof[line - 1] for line in cutoff["lines"]).encode())
            if checksum != cutoff["anchor_sha256"]:
                raise ValueError(f"Companion cutoff differs for {source}")
        checksum = _sha("\n".join(lines[line - 1] for line in sorted(anchors)).encode())
        if checksum != row["anchor_sha256"]:
            raise ValueError(f"Statement anchors differ for {source}:{page}")
    for card in oracle["cards"]:
        source, page = card["source_sha256"], card["physical_page"]
        if source_status[source] != "PASS":
            continue
        lines = load(source, page)
        for label, field in (("value", "printed_value"), ("header", "header_text"), ("unit", "unit_text")):
            _verify_span(card, label, card[field], lines)
    return source_status


def _same_position(card, captured):
    return (all(captured.get(key) == card[key] for key in ("variable", "native_unit", "chemical_basis"))
            and all((captured[f"{key}_anchor"]["locator"], captured[f"{key}_anchor"]["text"]) ==
                    (card[f"{key}_locator"], card[text])
                    for key, text in (("header", "header_text"), ("unit", "unit_text"), ("value", "printed_value"))))


def _same_display_position(card, exposed):
    context = exposed["context"]
    return ((exposed["source_sha256"], exposed["project_id"], exposed["locator"]) ==
            (card["source_sha256"], card["project_id"], card["value_locator"])
            and context.get("quantity_role") == card["variable"] and context.get("raw_unit") == card["native_unit"]
            and Decimal(context["raw_token"].replace(",", "")) == Decimal(card["printed_value"].replace(",", "")))


def _evidence(witnesses, expected, page):
    return any(set((page, line) for line in expected) & _lines(w.get("locator")) for w in witnesses)


def _cutoff_signature(value):
    analyte = unicodedata.normalize("NFKC", value["analyte"] or "").translate(str.maketrans("−–", "--"))
    return Decimal(value["amount"].replace(",", "")), value["unit"].casefold(), _text(analyte).replace(" ", "").upper()


def _operator(value):
    return (value or "").replace("≥", ">=").replace("≤", "<=")


def _cutoff_status(expected, actual, page):
    if not actual or actual["status"] == "UNBOUND":
        return "UNBOUND"
    page = expected.get("physical_page", page)
    if not _evidence(actual["witnesses"], expected["lines"], page):
        return "MISMATCH"
    printed = {**expected, "amount": expected["value"]}
    if alternatives := expected.get("contradictory_operators"):
        supported = {(_operator(item["value"]["operator"]), _cutoff_signature(item["value"]))
                     for item in actual.get("alternatives", ())
                     if _evidence(item["witnesses"], expected["lines"], page)}
        signature = _cutoff_signature(printed)
        return ("CONFLICT_PRESERVED" if actual["status"] == "CONFLICT"
                and supported == {(operator, signature) for operator in alternatives} else "MISMATCH")
    if actual["status"] != "BOUND":
        return "MISMATCH"
    reported = actual["value"]
    if _cutoff_signature(reported) != _cutoff_signature(printed):
        return "MISMATCH"
    if _operator(reported["operator"]) != _operator(expected["comparison"]):
        return "THRESHOLD_ONLY"
    return "MATCH"


def _date_status(expected, actual, page):
    if not actual or actual["status"] == "UNBOUND":
        return "UNBOUND"
    if expected["status"] != "BOUND" or actual["status"] != "BOUND":
        return "MISMATCH"
    value, witnesses = actual["value"], actual["witnesses"]
    if bridge := expected.get("bridge"):
        if not _evidence(witnesses, bridge["lines"], bridge["physical_page"]):
            return "MISMATCH"
    return ("MATCH" if (value["date"], value["precision"]) == (expected["date"], expected["precision"])
            and _evidence(witnesses, expected["lines"], page) else "MISMATCH")


def _scope_status(expected, actual, locators=()):
    if not actual:
        return "UNBOUND"
    if _text(actual) != _text(expected["table_label"]):
        return "MISMATCH"
    panel = expected["scope"]["panel_lines"]
    if panel and not ({(expected["physical_page"], line) for line in panel}
                      & set().union(*(_lines(locator) for locator in locators))):
        return "CAPTION_ONLY"
    return "MATCH"


def _category_status(expected, value, locator=None):
    if value in {None, "", "UNKNOWN_CONTEXT"}:
        return "UNBOUND"
    if value not in {expected["category"], _CATEGORIES.get(expected["category"])}:
        return "MISMATCH"
    return ("MATCH" if _evidence(({"locator": locator},), expected["category_lines"], expected["physical_page"])
            else "CATEGORY_VALUE_ONLY")


def _baseline_date(row, context):
    reported = context.get("estimate_effective_date")
    if reported in {None, "", "UNKNOWN_CONTEXT"}:
        return "UNBOUND"
    expected = row["estimate_date"]
    if reported == expected.get("date"):
        witness = {"locator": context.get("estimate_effective_date_locator")}
        return "MATCH" if _evidence((witness,), expected["lines"], row["physical_page"]) else "DATE_VALUE_ONLY"
    return "UNMEASURED"


def _preview(card, row, exposed):
    if exposed is None:
        return {"exposed": False}
    value = exposed["context"]
    page = row["physical_page"]
    caption = bool({(page, line) for line in row["caption_lines"]} & _lines(value.get("reported_table_locator")))
    cutoff = row["cutoff"]
    signature = re.sub(r"[,\s]", "", f"{cutoff['value']}{cutoff['unit']}{cutoff['analyte']}").casefold()
    display_cutoff = re.sub(r"^[<>≤≥]=?", "", value.get("reported_cutoff", ""))
    literal = re.sub(r"[,\s]", "", display_cutoff).casefold()
    proof = {"locator": value.get("reported_cutoff_locator")}
    bound = signature == literal and _evidence((proof,), cutoff["lines"], cutoff.get("physical_page", page))
    return {
        "exposed": True,
        "native_position": _same_display_position(card, exposed),
        "named_table": caption,
        "statement_scope": _scope_status(row, caption and exposed.get("scope"),
                                         (value.get("reported_scope_locator"),)),
        "category": _category_status(row, value.get("reported_resource_category"),
                                     value.get("reported_category_locator")),
        "cutoff_signature_and_link": bound,
        "date": _baseline_date(row, value),
    }


def _current(card, expected, captured, rows, exposed):
    if captured is None:
        return {"captured": False, "exposed": exposed is not None}
    row = rows[captured["statement_id"]]
    page = expected["physical_page"]
    exact_row = all(row[key] == expected[key] for key in ("source_sha256", "project_id", "physical_page", "row_locator"))
    named = exact_row and _text(row.get("caption")) == _text(expected["table_label"])
    categories = exposed["context"] if exposed else {}
    qualifiers = row["qualifiers"]["roles"]
    return {
        "captured": True, "exposed": exposed is not None,
        "native_position": exact_row and _same_position(card, captured),
        "exposed_native_position": _same_display_position(card, exposed) if exposed else False,
        "named_table": named,
        "statement_scope": _scope_status(expected, named and row.get("scope"),
                                         (row.get("scope_locator"), categories.get("reported_scope_locator"))),
        "category": _category_status(expected, row.get("category") or categories.get("reported_resource_category"),
                                     row.get("category_locator") or categories.get("reported_category_locator")),
        "cutoff": _cutoff_status(expected["cutoff"], qualifiers.get("CUTOFF"), page),
        "date": _date_status(expected["estimate_date"], qualifiers.get("ESTIMATE_EFFECTIVE_DATE"), page),
        "relationship_id": captured["statement_id"],
    }


def _exposed(package):
    if package is None:
        return {}
    return {item["context"]["candidate_id"]: item for item in package["review_only"]
            if "candidate_id" in item["context"]}


def _counts(cards, side):
    totals = Counter()
    for card in cards:
        for key, result in card.get(side, {}).items():
            if key == "relationship_id":
                continue
            if isinstance(result, bool):
                totals[key] += int(result)
            else:
                totals[f"{key}:{result}"] += 1
    return dict(totals)


def evaluate(oracle, receipt, display, objects, baseline=None):
    relations = receipt["statement_relationships"]
    if oracle["schema"] != ORACLE or relations["schema"] != RELATIONSHIPS:
        raise ValueError("Unexpected resource relationship evaluation schema")
    status = verify_sources(oracle, objects)
    observed, references = _exposed(display), _exposed(baseline)
    cards = []
    seen_cards, seen_candidates = set(), set()
    for card in oracle["cards"]:
        expected = oracle["statements"][card["statement_id"]]
        candidate_id, = card["candidate_ids"]
        keys = ("source_sha256", "project_id", "physical_page")
        if (card["card_id"] in seen_cards or candidate_id in seen_candidates
                or any(card[key] != expected[key] for key in keys)):
            raise ValueError("Gold annotations do not refer to unique positions on the reviewed statement")
        seen_cards.add(card["card_id"])
        seen_candidates.add(candidate_id)
        result = {key: card[key] for key in ("card_id", "statement_id", "source_sha256", "physical_page", "variable")}
        result.update(candidate_id=candidate_id, source_integrity=status[card["source_sha256"]])
        if result["source_integrity"] == "PASS":
            exposure = observed.get(candidate_id)
            result["current"] = _current(card, expected, relations["positions"].get(candidate_id),
                                         relations["rows"], exposure)
            result["current_preview"] = _preview(card, expected, exposure)
            if baseline is not None:
                result["baseline_preview"] = _preview(card, expected, references.get(candidate_id))
        cards.append(result)
    return {
        "schema": SCHEMA, "metric_scope": "Fixed developer-observed PR69 review queue",
        "full_corpus_precision": "UNMEASURED",
        "denominators": {"cards": len(cards), "statements": len(oracle["statements"]), "source_documents": len(status),
                         "date_positive_cards": sum(oracle["statements"][card["statement_id"]]["estimate_date"]["status"]
                                                    == "BOUND" for card in oracle["cards"])},
        "source_integrity": status, "current": _counts(cards, "current"),
        "current_preview": _counts(cards, "current_preview"),
        "baseline": ({**_counts(cards, "baseline_preview"), "captured": "UNMEASURED",
                      "cutoff_comparator": "UNMEASURED"} if baseline is not None else "NOT_RUN"),
        "non_gold_captured_positions": len(set(relations["positions"]) - {card["candidate_id"] for card in cards}),
        "cards": cards,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", default=DEFAULT_ORACLE, type=Path)
    parser.add_argument("--display", required=True, type=Path, help="Directory containing the display and receipt")
    parser.add_argument("--baseline-display", type=Path, help="Directory of the prior replayed display package")
    parser.add_argument("--objects", required=True, type=Path, help="CAS objects named by SHA-256")
    parser.add_argument("--out", required=True, type=Path)
    options = parser.parse_args()
    files = {
        "oracle": options.oracle, "receipt": options.display / "display_package_receipt.json",
        "display": options.display / "census_display.json",
    }
    if options.baseline_display:
        files["baseline"] = options.baseline_display / "census_display.json"
    raw = {name: path.read_bytes() for name, path in files.items()}
    result = evaluate(**{name: json.loads(value) for name, value in raw.items()}, objects=options.objects)
    result["input_sha256"] = {name: _sha(data) for name, data in raw.items()}
    options.out.parent.mkdir(parents=True, exist_ok=True)
    options.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("denominators", "current", "current_preview", "baseline")}, sort_keys=True))


if __name__ == "__main__":
    main()
