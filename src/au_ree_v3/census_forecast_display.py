"""Project verified engineering study evidence into Census forecast and product fields."""

from decimal import Decimal
from hashlib import sha256
import json
import re

from .census_display_evidence import source_anchor
from .census_historical_studies import historical_forecast_cases, reported_study_facts, study_region
from .census_public_disclosures import exact_public_response, public_intake_rows
from .census_resource_quantity_lanes import bound_line_anchor, read_line_spans, read_quantity_lane, unique_match
from .contracts.temporal import evaluate_temporal
from .development import bind_native_quote, read_publication_milestone
from .documents import DocumentError
from .exchange_listing import same_registered_issuer
from .forecast import forecast_display_labels, review_captured_production_scenario
from .normalization import reported_interval
from .observations import NUMBER
from .resource_table_binding import column_spans_overlap, header_column_rail, is_numbered_table_caption
from .sources import IntegrityError, validate_edition_proofs
from .table_geometry import open_table_geometry

_METHOD = "census-display-original-facts-v1"
_REPORTED_ENVELOPES = "census-reported-production-envelopes-v1"
_REPORTED_SHIPMENTS = "census-reported-product-shipments-v1"
_ANNUAL_PRODUCT_TABLE = "census-native-annual-product-table-v1"
_PRODUCT_DESCRIPTION = "census-native-study-product-description-v1"
_STAGED_PRODUCT_RATE = "census-native-staged-product-rate-v1"
_STEADY_STATE_PRODUCT = "census-native-steady-state-production-v1"
_ARCHIVED_STUDY_PRODUCT = "census-archived-study-product-v1"
_ARCHIVED_STUDY_RATE = "census-archived-study-annual-rate-v1"
_REPORTED_PRODUCT_CLAUSES = (
    re.compile(r"produce (?P<product>intermediate [A-Za-z -]+ products?) and an? "
               r"(?P<coproduct>[A-Za-z -]+ co-product)", re.I),
    re.compile(r"the final saleable product produced by the [A-Za-z -]+ circuit is "
               r"(?P<product>[A-Za-z -]+ concentrate) containing average levels of "
               rf"{NUMBER}% [A-Za-z]+ and {NUMBER} g/t [A-Za-z]+\.", re.I),
    re.compile(rf"producing an average of {NUMBER} ktpa of (?P<product>[A-Za-z -]+ zircon flour)", re.I),
)
_STAGED_REO_RATE = re.compile(
    rf"\bproduction at (?P<first>{NUMBER}) (?P<first_unit>tonnes per annum \(tpa\)) and "
    rf"(?P<second>{NUMBER}) (?P<second_unit>tpa) of (?P<product>Rare Earths oxides equivalents) respectively$", re.I,
)
_STAGED_REO_PERIOD = re.compile(
    rf"\bin (?P<first_period>year [a-z]+) of operation when forecast production is equivalent to "
    rf"(?P<first>{NUMBER}) tonnes of Rare Earths oxide \(REO\), increasing to A\${NUMBER} million in "
    rf"(?P<second_period>year [a-z]+) as expected project volumes increase to (?P<second>{NUMBER}) tonnes of REO\.$", re.I,
)
_RECOVERED_METAL_RATE = re.compile(
    rf"Average annual production of (?P<first>{NUMBER}) tonnes of (?P<metal>[a-z]+) and "
    rf"(?P<second>{NUMBER}) ounces of (?P<precious>[a-z]+) anticipated over a "
    r"(?P<years>[1-9][0-9]*) year production period \(recovered metal\)\.", re.I,
)
_ZIRCON_FLOUR_RATE = re.compile(rf"producing an average of (?P<amount>{NUMBER}) ktpa of (?P<product>[a-z -]+ zircon flour)", re.I)
_ALLOY_PRODUCT = re.compile(r"(?P<name>[A-Za-z][A-Za-z -]+) \((?P<symbol>[A-Za-z][A-Za-z0-9]+)\)")
_STEADY_AND_LIFETIME = re.compile(rf"(?P<annual>{NUMBER}) tpa / {NUMBER} kt")
_CONCENTRATE_OUTPUT = re.compile(
    rf"\bto produce (?:an?\s+|[~≈]?{NUMBER}\s*ktpa\s+)?(heavy mineral concentrate)\b", re.I,
)
_STAGED_OUTPUTS = re.compile(
    r"This Scoping Study contemplates two fundamental products, produced in sequence from "
    r"(?P<first_stage>Stage \d+) and (?P<second_stage>Stage \d+), respectively: "
    r"a (?P<first>direct shipping ore \(DSO\) rock phosphate) and a "
    r"(?P<second>phosphate[-–]rare earth mineral concentrate)\.", re.I,
)
_PRODUCTION_STAGE = re.compile(r"Stage [1-9]\d*[a-z]?")
_DRY_ANNUAL_RATE = re.compile(r"Av\. prod\. rate \(dry\) \((?P<unit>ktpa|tpa)\)")
_OUTBOUND_PROCESSING = re.compile(
    r"The (?P<material>[A-Z][A-Z0-9]{1,9}) (?:is|will be) transported by (?:freight|rail|road|truck|ship) "
    r"to [\w .’'-]+ (?:port|terminal) for further processing", re.I,
)
_ENVELOPE_DIMENSIONS = (
    (rf"MINING RATE ({NUMBER})m tonnes per annum \(Mtpa\)", rf"({NUMBER}) Mtpa\b"),
    (rf"MINE LIFE ({NUMBER})yrs Estimated mine life", rf"Min Mine Life \(Years\) ({NUMBER})$"),
)
_SOLD_REE_OXIDES = re.compile(
    r"\bProduct Sold [–—-] (?P<label>Neodymium \+ Praseodymium oxide \(combined\)|"
    r"(?:Lanthanum|Cerium|Praseodymium|Neodymium|Samarium|Europium|Gadolinium|Terbium|Dysprosium|"
    r"Holmium|Erbium|Thulium|Ytterbium|Lutetium|Yttrium) oxide) "
    rf"(?:kt|t) {NUMBER}(?=\s|$)", re.I,
)


def read_alternative_edition(pin, survey, timezone):
    """Replay a separately pinned ASX edition and its own immutable announcement date."""
    from .issuer_publication import PUBLICATION_SCHEMA, is_dated_asx_pdf, verify_publisher_edition
    from .public_intake_schedule import verify_intake_objects
    from .public_source_intake import RECEIPT_SCHEMA

    intake, digest, url = (pin[key] for key in ("intake_sha256", "source_sha256", "url"))
    if not is_dated_asx_pdf(url) or digest == pin["original_expected_sha256"]:
        raise ValueError("An alternative study edition requires its own dated ASX source")
    receipt = json.loads(survey.cas.read(intake))
    if receipt["schema"] != RECEIPT_SCHEMA:
        raise ValueError("An alternative study edition requires an exact public intake receipt")
    matches = [r for r in receipt["entries"] if r["url"] == url and r["status"] == "FETCHED"]
    if len(matches) != 1:
        raise ValueError("The alternative ASX edition has an ambiguous receipt")
    row, = matches
    capture = row["response"]
    if (capture["sha256"], capture["final_url"], capture["http_status"], capture["response_mime"]) != (
            digest, url, 200, "application/pdf"):
        raise ValueError("The alternative ASX edition differs from its capture")
    verify_intake_objects(survey.cas, row)
    edition = {"sha256": digest, "source_key": f"display-asx-{digest[:24]}", "receipt_sha256": intake,
               "edition_id": sha256(f"{url}\n{digest}".encode()).hexdigest(), "url": url, "final_url": url,
               "acquired_at": capture["at"], "reacquired_at": None}
    witness = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH",
               "source_sha256": digest, "capture_sha256": intake}
    proof = verify_publisher_edition(witness, receipt={"requested_url": url, "final_url": url},
                                    edition=edition, timezone=timezone, reference_sha=intake)
    if proof.public_on != pin["release_day"]:
        raise ValueError("The alternative ASX edition disagrees with the pinned publication clock")
    return edition, proof


def alternative_study_facts(pin, cases, project, survey, timezone, cutoff):
    """Revalidate stage and rate bindings from a separately acquired source edition."""
    from .development import DATED_STUDY_POLICY_V2, bind_native_quote, study_results_released
    from .forecast import review_bound_production_scenario

    edition, proof = read_alternative_edition(pin, survey, timezone)
    digest, day = edition["sha256"], proof.public_on
    document = survey.cache.pdf(survey.cas.read(digest), digest)
    release = pin["release_claim"]
    anchor = bind_native_quote(document, edition["source_key"], release["page"], release["quote"],
                               "DEVELOPMENT_STAGE_CLAIM")
    stage = pin["study_stage"]
    if day > cutoff or not study_results_released(stage, anchor.quote, policy=DATED_STUDY_POLICY_V2):
        return
    checked = []
    for case in cases:
        if case["case_id"] not in pin["cases"]:
            continue
        if (case["project_id"], case["source_sha256"]) != (project.project_id, pin["original_expected_sha256"]):
            raise ValueError("Alternative source and the registered study binding differ")
        result = review_bound_production_scenario(document, edition, case, (proof,), cutoff, project.name)
        if result["status"] == "VERIFIED_SHADOW":
            checked.append((case, result))
    if not checked:
        return
    case, _ = checked[0]
    witness = source_anchor(edition, page=anchor.page, quote=anchor.quote, locator=anchor.locator,
                            published_at=day, former_source_sha256=pin["original_expected_sha256"],
                            intake_sha256=edition["receipt_sha256"], rule=_METHOD)
    yield "latest_study", f"{stage} · {day}", "PUBLISHED_MILESTONE", witness, {
        "statement_date": day, "scope": case["study"], "date_basis": "RESULTS_RELEASE_DATE",
    }
    for case, verified in checked:
        yield from forecast_display_rows(edition, case, verified, day,
                                          former_source_sha256=pin["original_expected_sha256"],
                                          intake_sha256=edition["receipt_sha256"])


def forecast_display_rows(edition, case, verified, day, **metadata):
    raw = verified["raw_observation"]
    rate = verified["evidence"][0]
    context = verified["scenario_context"]
    product, period = forecast_display_labels(case["scenario"])
    if throughput := context.get("reported_ore_throughput"):
        period = f'{period} · {throughput["value"]} {throughput["unit"]} ore throughput'
    witness = source_anchor(edition, page=rate["page"], quote=rate["quote"], locator=rate["locator"],
                            published_at=day, rule=_METHOD, **metadata)
    fields = {"statement_date": day, "scope": case["study"], "basis": context["chemical_basis"],
              "statement_id": raw["scope_id"], "context": {**context, "period": period}}
    yield "product", product, case["role"], witness, fields
    amount = " ".join(v for v in (context.get("precision_qualifier"), raw["raw_value"]) if v)
    if throughput:
        fields = {**fields, "context": {**fields["context"], "product_label": product}}
    yield "forecast_annual_output", amount, case["role"], witness, {
        **fields, "raw_value": raw["raw_value"], "raw_unit": raw["raw_unit"], "unit": raw["raw_unit"],
    }


def sold_product_rows(document, study, scope, day, table):
    """Read product identities inside a verified physicals table without projecting its masses."""
    source = study["sha256"]
    page = table["page"]
    if page != study["metadata"]["study_outcome"]["page"]:
        return
    heading, end = (
        bind_native_quote(document, source, page, table[side], "STUDY_PRODUCT_SCHEDULE") for side in ("heading", "end")
    )
    text = " ".join(document.locate(page).text.split())
    if heading.text_span["end"] >= end.text_span["start"]:
        return
    panel = text[heading.text_span["end"]:end.text_span["start"]]
    products = list(_SOLD_REE_OXIDES.finditer(panel))
    labels = [product["label"] for product in products]
    if len({label.casefold() for label in labels}) != len(labels):
        return
    for product in products:
        anchor = bind_native_quote(document, source, page, product[0], "STUDY_SALEABLE_PRODUCT")
        proof = {**study, "page": page, "quote": anchor.quote, "locator": anchor.locator,
                 "metadata": {**study["metadata"], "table_heading": heading.to_dict(), "product_role": "SALEABLE_PRODUCT"}}
        yield "product", product["label"], "FORECAST", proof, {
            "scope": scope, "statement_date": day,
            "context": {"role": "FORECAST", "basis": "Study saleable product", "product_basis": product["label"]},
        }


def _annual_product_table_headers(document, scope, table):
    page = table["page"]
    asset = re.escape(table["asset"])
    subject, caption = (bound_line_anchor(document, table[name]) for name in ("subject", "caption"))
    period_line, product_line, rate_line = table["header_lines"]
    first_row, last_row = table["body_lines"]
    if not (subject and caption and subject["page"] == caption["page"] == page
            and re.match(rf"^{asset}\b", scope, re.I)
            and re.match(rf"^{asset}\b", subject["quote"], re.I)
            and re.search(rf"\b{asset}\b", caption["quote"], re.I)
            and period_line < product_line < rate_line < first_row <= last_row
            and subject["locator"] == f"PDF page {page}, line {table['subject_line']}"
            and caption["locator"] == f"PDF page {page}, line {last_row + 1}"
            and table["subject_line"] < period_line):
        raise ValueError("Annual products must be inside the named original study table")
    period = unique_match(span for span in read_line_spans(document, page, period_line) if span.text == "Average Annual")
    product = unique_match(span for span in read_line_spans(document, page, product_line) if span.text == "Product")
    rate = unique_match(span for span in read_line_spans(document, page, rate_line) if span.text == "Production (t)")
    if not (period and product and rate and column_spans_overlap(period, rate)
            and not column_spans_overlap(product, rate)):
        raise ValueError("The source does not bind average annual production to the printed tonnes column")
    return subject, caption, period, product, rate


def annual_product_rows(document, study, scope, day, table):
    """Read an explicit average-annual product column separately from nearby shipment sizes."""
    if document.source_sha256 != study["sha256"]:
        raise ValueError("Annual product rows require the same edition as the verified study")
    subject, caption, period, product, rate = _annual_product_table_headers(document, scope, table)
    page = table["page"]
    first, last = table["body_lines"]
    labels = set()
    for row in range(first, last + 1):
        label = unique_match(span for span in read_line_spans(document, page, row) if column_spans_overlap(product, span))
        reading = read_quantity_lane(document, page, {"heading": (rate.line, rate.text), "unit": "t", "row": row})
        if (not label or not reading or not re.fullmatch(r"[A-Za-z][A-Za-z -]+", label.text)
                or label.text.casefold() in labels | {"total", "subtotal"}):
            raise ValueError("The source must identify one individual product and one annual rate per row")
        labels.add(label.text.casefold())
        token, _, _, anchor = reading
        point, low, high = reported_interval(token)
        if point <= 0:
            raise ValueError("The source must report a positive annual product rate")
        proof = {
            **study, "page": page, "quote": " ".join(document.locate(page, line=row).text.split()),
            "locator": anchor.to_dict()["locator"],
            "metadata": {
                **study["metadata"], "rule": _ANNUAL_PRODUCT_TABLE, "project_scope": subject,
                "table_caption": caption, "period_heading": period.to_dict(), "rate_heading": rate.to_dict(),
                "product_label": label.to_dict(), "rate_value": anchor.to_dict(),
                "printed_decimal_interval": [format(low, "f"), format(high, "f")],
            },
        }
        fields = {"scope": scope, "statement_date": day, "material": "SALEABLE_PRODUCT",
                  "context": {"role": "FORECAST", "period": "Average annual production", "product_basis": label.text}}
        yield "product", label.text, "FORECAST", proof, fields
        yield "forecast_annual_output", token, "FORECAST", proof, {
            **fields, "raw_value": token, "raw_unit": "t", "unit": "t/yr",
            "context": {**fields["context"], "product_label": label.text},
        }


def _bound_forecast_document(pin, editions, project, survey, timezone):
    digest = pin["source_sha256"]
    edition = editions[digest]
    if edition["receipt_sha256"] != pin["receipt_sha256"] or project.project_id not in edition["project_ids"]:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PROJECT_SCOPE_UNBOUND")
    proofs = validate_edition_proofs(survey.cas, edition, timezone)
    return edition, survey.cache.pdf(survey.cas.read(digest), digest), proofs


def _product_description_study(pin, project, document, edition, proofs, cutoff, studies):
    page = pin["page"]
    subject = pin["subject"]
    if not re.match(rf"^{re.escape(subject)}(?!\w)", project.name, re.I):
        return None
    if notice := pin.get("issuer_notice"):
        day, _, anchors, temporal = read_publication_milestone(notice, edition, document, proofs, cutoff)
        if (temporal.status != "ELIGIBLE" or notice["scope_quote"] != subject or notice["page"] >= page
                or not same_registered_issuer(notice["issuer_name"], project.developer)
                or not notice["issuer_quote"].casefold().startswith(notice["issuer_name"].casefold())):
            return None
        return day, "PUBLICATION_UPPER_BOUND", day, {"temporal_decision_id": temporal.decision_id,
                                                    "study_evidence": [anchor.to_dict() for anchor in anchors]}
    study = unique_match(item for item in studies
                         if item["origin"] == "PUBLISHED_MILESTONE" and item["scope"] == project.name
                         and (item["evidence"]["sha256"], item["evidence"]["page"]) == (edition["sha256"], page)
                         and re.search(rf"\b{re.escape(subject)}\b", item["evidence"]["quote"], re.I))
    if not study:
        return None
    temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, observation_role="DOCUMENT",
                                 acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs)
    if temporal.status != "ELIGIBLE":
        return None
    return study["statement_date"], study["date_basis"], study["evidence"]["published_at"], {
        "temporal_decision_id": temporal.decision_id, "public_by": temporal.earliest_proven_public_date,
        "study_evidence": study["evidence"],
    }


def product_description_rows(pin, editions, project, survey, timezone, cutoff, studies):
    """Keep native engineering product descriptions in their verified study scope."""
    edition, document, proofs = _bound_forecast_document(pin, editions, project, survey, timezone)
    study = _product_description_study(pin, project, document, edition, proofs, cutoff, studies)
    if not study:
        return
    page = pin["page"]
    with open_table_geometry(survey.cas.read(edition["sha256"]), "pymupdf") as reader:
        panel = study_region(reader, page, pin["description"])
    quote = panel["quote"]
    if pin.get("issuer_notice"):
        matched = _STAGED_OUTPUTS.fullmatch(quote)
        products = [(matched[key], matched[f"{key}_stage"]) for key in ("first", "second")] if matched else ()
    else:
        product = unique_match(_CONCENTRATE_OUTPUT.finditer(quote))
        scoped = re.search(rf"\b{re.escape(pin['subject'])}\b", quote, re.I)
        products = [(product[1], "Proposed mine concentrate")] if scoped and product else ()
    day, date_basis, publication, evidence = study
    anchor = source_anchor(edition, page=page, quote=quote, locator=panel["locator"], published_at=publication,
                           rule=_PRODUCT_DESCRIPTION, receipt_sha256=edition["receipt_sha256"], **evidence)
    for product, phase in products:
        yield "product", product, "FORECAST", anchor, {
            "scope": project.name, "statement_date": day, "date_basis": date_basis,
            "context": {"role": "FORECAST", "period": phase, "product_basis": product},
        }


def _production_stage_lanes(document, page, rows, headers):
    labels = ("Product type", _DRY_ANNUAL_RATE, "Duration (yr)")
    lanes = []
    for row, label in zip(rows, labels, strict=True):
        title, *values = read_line_spans(document, page, row)
        valid = label.fullmatch(title.text) if isinstance(label, re.Pattern) else title.text == label
        rails = tuple(header_column_rail(span, headers, False) for span in values)
        if not valid or rails != headers:
            raise ValueError("Staged production rows must bind uniquely to the printed stage headings")
        lanes.append((title, values))
    return lanes


def read_staged_production_table(document, table):
    """Read phase-specific dry product rates and durations from one study's nominal case."""
    page, header = table["page"], table["header_line"]
    product, rate, duration = table["row_lines"]
    caption = bound_line_anchor(document, table["caption"])
    if not (caption and caption["page"] == page and re.fullmatch(
            r"Table \d+(?:-\d+)?: Project financial metrics [–—-] nominal case", caption["quote"], re.I)):
        raise ValueError("Staged product rates require the named nominal-case table")
    caption_line = int(caption["locator"].rsplit(" ", 1)[-1])
    if not caption_line < header < product < rate < duration:
        raise ValueError("Production rows must follow their scenario and heading")
    if any(is_numbered_table_caption(document.locate(page, line=line).text)
           for line in range(caption_line + 1, duration + 1)):
        raise ValueError("Staged product rates cannot cross table boundaries")
    title, *stages = read_line_spans(document, page, header)
    if (title.text != "Production physicals" or len(stages) < 2 or len(set(s.text for s in stages)) != len(stages)
            or not all(_PRODUCTION_STAGE.fullmatch(s.text) for s in stages)):
        raise ValueError("Staged production requires distinct printed phase headings")
    (product_name, products), (rate_name, rates), (duration_name, durations) = _production_stage_lanes(
        document, page, (product, rate, duration), tuple(stages))
    if not all(re.fullmatch(r"[A-Za-z][A-Za-z -]*", label.text) for label in products):
        raise ValueError("Each phase needs an identified product")
    if not all(re.fullmatch(NUMBER, value.text) and reported_interval(value.text)[0] > 0 for value in (*rates, *durations)):
        raise ValueError("Each phase needs a positive rate and duration")
    scope = {"table_caption": caption, "production_heading": title.to_dict(), "product_row": product_name.to_dict(),
             "annual_rate_row": rate_name.to_dict(), "duration_row": duration_name.to_dict()}
    return _DRY_ANNUAL_RATE.fullmatch(rate_name.text)["unit"], scope, tuple(zip(stages, products, rates, durations, strict=True))


def staged_product_rate_rows(pin, editions, project, survey, timezone, cutoff, studies):
    """Project the original rates under their verified study and individual stage periods."""
    edition, document, proofs = _bound_forecast_document(pin, editions, project, survey, timezone)
    study = _product_description_study(pin, project, document, edition, proofs, cutoff, studies)
    if not (study and pin.get("issuer_notice")):
        return
    table = pin["staged_production"]
    if table["page"] <= pin["page"]:
        return
    raw_unit, scope, readings = read_staged_production_table(document, table)
    unit = "kt/yr" if raw_unit == "ktpa" else "t/yr"
    day, date_basis, publication, evidence = study
    for stage, product, amount, duration in readings:
        _, low, high = reported_interval(amount.text)
        quote = " ".join(document.locate(amount.physical_page, line=amount.line).text.split())
        anchor = source_anchor(edition, page=amount.physical_page, quote=quote, locator=amount.to_dict()["locator"],
                               published_at=publication, rule=_STAGED_PRODUCT_RATE,
                               receipt_sha256=edition["receipt_sha256"], **evidence, **scope,
                               phase_heading=stage.to_dict(), printed_product=product.to_dict(),
                               printed_rate=amount.to_dict(), printed_duration=duration.to_dict(),
                               printed_decimal_interval=[format(n, "f") for n in (low, high)])
        yield "forecast_annual_output", amount.text, "FORECAST", anchor, {
            "scope": project.name, "statement_date": day, "date_basis": date_basis,
            "raw_value": amount.text, "raw_unit": raw_unit, "unit": unit,
            "context": {"role": "FORECAST", "period": f"{stage.text} average ({duration.text} yr)",
                        "scenario": "Nominal case", "material_basis": "Dry product", "product_basis": product.text,
                        "product_label": product.text},
        }


def read_steady_state_product(document, profile):
    """Read the forecast rate and check it against the separately reported product and period."""
    table, product, crosscheck = (bound_line_anchor(document, profile[key]) for key in ("table", "product", "crosscheck"))
    if not all((table, product, crosscheck)):
        raise ValueError("The product rate needs pinned table, product and corroborating rate anchors")
    page, header_line, row_line = table["page"], profile["header"], profile["row"]
    if (table["locator"] != f"PDF page {page}, line {profile['table_line']}"
            or not profile["table_line"] < header_line < row_line
            or any(is_numbered_table_caption(line) for line in document.pages[page-1].splitlines()[profile["table_line"]:row_line])):
        raise ValueError("The forecast row must follow its physical table header")
    headers = read_line_spans(document, page, header_line)
    outcome_header = unique_match(item for item in headers if item.text == "Outcome")
    units_header = unique_match(item for item in headers if item.text == "Unit")
    product_heading, product_label = read_line_spans(document, product["page"], profile["product_line"])
    name = _ALLOY_PRODUCT.fullmatch(product_label.text)
    label, unit, amount = read_line_spans(document, page, row_line)
    if not name or label.text != f"{name['name']} Steady-State Production Rate" or unit.text != f"tpa {name['symbol']}":
        raise ValueError("The source row does not name the same steady-state product and unit")
    if not outcome_header or not units_header or not (
            column_spans_overlap(outcome_header, amount) and column_spans_overlap(units_header, unit)):
        raise ValueError("The amount or unit does not align with its printed table column")
    check_label, check_value = read_line_spans(document, crosscheck["page"], profile["crosscheck_line"])
    comparison = _STEADY_AND_LIFETIME.fullmatch(check_value.text)
    if (product["page"] != crosscheck["page"] or product_heading.text != "Product"
            or product["locator"] != f"PDF page {product['page']}, line {profile['product_line']}"
            or crosscheck["locator"] != f"PDF page {crosscheck['page']}, line {profile['crosscheck_line']}"
            or check_label.text != f"Steady-state / LOM {name['symbol']} Production"
            or not comparison or comparison["annual"] != amount.text):
        raise ValueError("The forecast must match the steady-state amount in the study summary")
    value, low, high = reported_interval(amount.text)
    if value <= 0:
        raise ValueError("The reported annual amount must be positive")
    return product_label, amount, {"table_caption": table, "reported_unit": unit.to_dict(),
                                  "period_crosscheck": crosscheck, "product_anchor": product,
                                  "printed_decimal_interval": [format(number, "f") for number in (low, high)]}


def steady_state_product_rows(pin, editions, project, survey, timezone, cutoff, studies):
    edition, document, proofs = _bound_forecast_document(pin, editions, project, survey, timezone)
    scope, stage, day = (pin[key] for key in ("scope", "stage", "statement_date"))
    study = unique_match(item for item in studies
                         if item["origin"] == "PUBLISHED_MILESTONE" and item["scope"] == scope
                         and item["context"]["stage"] == stage and item["statement_date"] == day
                         and item["evidence"]["sha256"] == edition["sha256"]
                         and item["evidence"]["metadata"].get("source_capture_sha256") == edition["receipt_sha256"])
    if not study:
        return
    temporal = evaluate_temporal(source_sha256=edition["sha256"], cutoff=cutoff, observation_role="FORECAST",
                                 publication_date=study["evidence"]["published_at"], acquired_at=edition["acquired_at"],
                                 reacquired_at=edition["reacquired_at"], evidence=proofs)
    if temporal.status != "ELIGIBLE":
        return
    product, amount, witnesses = read_steady_state_product(document, pin["steady_state_production"])
    evidence = {"rule": _STEADY_STATE_PRODUCT, "source_capture_sha256": edition["receipt_sha256"],
                "temporal_decision_id": temporal.decision_id, "study_evidence": study["evidence"], **witnesses}
    fields = {"scope": scope, "statement_date": day, "date_basis": study["date_basis"], "material": "SALEABLE_PRODUCT",
              "context": {"role": "FORECAST", "period": "Steady-state production", "product_basis": product.text,
                          "product_label": product.text}}
    anchor = source_anchor(edition, page=product.physical_page, quote=product.text, locator=product.to_dict()["locator"],
                           published_at=temporal.publication_date, **evidence)
    yield "product", product.text, "FORECAST", anchor, fields
    quote = " ".join(document.locate(amount.physical_page, line=amount.line).text.split())
    anchor = source_anchor(edition, page=amount.physical_page, quote=quote, locator=amount.to_dict()["locator"],
                           published_at=temporal.publication_date, **evidence)
    yield "forecast_annual_output", amount.text, "FORECAST", anchor, {
        **fields, "raw_value": amount.text, "raw_unit": evidence["reported_unit"]["text"], "unit": "t/yr",
    }


def _bound_archived_study(pin, survey, cutoff, studies):
    sha, intake, url = (pin[key] for key in ("source_sha256", "intake_sha256", "url"))
    scope, stage, day = (pin[key] for key in ("scope", "stage", "statement_date"))
    study = unique_match(item for item in studies
                         if item["origin"] == "PUBLISHED_MILESTONE" and item["scope"] == scope
                         and item["context"]["stage"] == stage and item["statement_date"] == day
                         and item["evidence"]["sha256"] == sha and item["evidence"]["url"] == url)
    if not study:
        return
    evidence = study["evidence"]
    publication = evidence["published_at"]
    provenance = evidence["metadata"]
    capture = provenance.get("report_intake_sha256", provenance.get("intake_sha256"))
    if not publication or not day <= publication <= cutoff or capture != intake or not provenance.get("temporal_decision_id"):
        return
    response = exact_public_response(survey.cas, public_intake_rows(survey.cas, intake), url, "application/pdf")
    if response["sha256"] != sha:
        return
    document = survey.cache.pdf(survey.cas.read(sha), sha)
    scope_pin = pin["scope_anchor"]
    asset = bind_native_quote(document, sha, scope_pin["page"], scope_pin["quote"], "STUDY_PROJECT_IDENTITY")
    if not re.search(rf"(?<!\w){re.escape(scope)}(?!\w)", asset.quote, re.I):
        return
    return document, study, asset


def archived_study_product_rows(pin, survey, cutoff, studies):
    """Read product text from the exact report that proves the named study milestone."""
    if (bound := _bound_archived_study(pin, survey, cutoff, studies)) is None:
        return
    document, study, asset = bound
    sha, intake, url = (pin[key] for key in ("source_sha256", "intake_sha256", "url"))
    report, evidence = pin["product_report"], study["evidence"]
    clause = bind_native_quote(document, sha, report["page"], report["quote"], "STUDY_SALEABLE_PRODUCT")
    match = unique_match(found for pattern in _REPORTED_PRODUCT_CLAUSES if (found := pattern.fullmatch(clause.quote)))
    if not match:
        return
    for product in match.groupdict().values():
        anchor = bind_native_quote(document, sha, clause.page, product, "STUDY_SALEABLE_PRODUCT", context=clause.quote)
        proof = source_anchor({"sha256": sha, "final_url": url}, page=anchor.page, quote=clause.quote, locator=anchor.locator,
                              published_at=evidence["published_at"], rule=_ARCHIVED_STUDY_PRODUCT, intake_sha256=intake,
                              study_evidence=evidence, temporal_decision_id=evidence["metadata"]["temporal_decision_id"],
                              product_anchor=anchor.to_dict(), scope_anchor=asset.to_dict())
        yield "product", product, "FORECAST", proof, {
            "scope": study["scope"], "statement_date": study["statement_date"], "date_basis": study["date_basis"],
            "context": {"role": "FORECAST", "period": "Published study product", "product_basis": product},
        }


def _reported_annual_rates(quote, period_quote):
    if period_quote:
        rate, period = _STAGED_REO_RATE.search(quote), _STAGED_REO_PERIOD.search(period_quote)
        if (rate and period and period["first_period"].lower() != period["second_period"].lower()
                and all(rate[key] == period[key] for key in ("first", "second"))):
            for key in ("first", "second"):
                yield rate[key], rate[f"{key}_unit"], "t/yr", rate["product"], period[f"{key}_period"] + " of operation"
    elif match := _RECOVERED_METAL_RATE.fullmatch(quote):
        period = f"Average annual production over {match['years']} years"
        yield match["first"], "tonnes", "t/yr", f"{match['metal']} (recovered metal)", period
        yield match["second"], "ounces", "oz/yr", f"{match['precious']} (recovered metal)", period
    elif match := _ZIRCON_FLOUR_RATE.fullmatch(quote):
        yield match["amount"], "ktpa", "kt/yr", match["product"], "Average annual production"


def archived_study_rate_rows(pin, survey, cutoff, studies):
    """Bind native annual rates and their material and production periods to the selected study."""
    if (bound := _bound_archived_study(pin, survey, cutoff, studies)) is None:
        return
    document, study, asset = bound
    sha, intake, url = (pin[key] for key in ("source_sha256", "intake_sha256", "url"))
    report, evidence = pin["annual_rate"], study["evidence"]
    clause = bind_native_quote(document, sha, report["page"], report["quote"], "STUDY_ANNUAL_RATE")
    period_pin = report.get("period_anchor")
    period = (bind_native_quote(document, sha, period_pin["page"], period_pin["quote"], "STUDY_PRODUCTION_PERIOD")
              if period_pin else None)
    proof_context = {"scope_anchor": asset.to_dict(), "study_evidence": evidence}
    if period:
        proof_context["period_anchor"] = period.to_dict()
    rows = []
    for amount, raw_unit, unit, product, duration in _reported_annual_rates(clause.quote, period.quote if period else ""):
        value, low, high = reported_interval(amount)
        if value <= 0:
            return
        anchor = bind_native_quote(document, sha, clause.page, amount, "STUDY_ANNUAL_RATE", context=clause.quote)
        proof = source_anchor({"sha256": sha, "final_url": url}, page=anchor.page, quote=clause.quote, locator=anchor.locator,
                              published_at=evidence["published_at"], rule=_ARCHIVED_STUDY_RATE, intake_sha256=intake,
                              temporal_decision_id=evidence["metadata"]["temporal_decision_id"], rate_anchor=anchor.to_dict(),
                              printed_decimal_interval=[format(number, "f") for number in (low, high)], **proof_context)
        rows.append(("forecast_annual_output", amount, "FORECAST", proof, {
            "scope": study["scope"], "statement_date": study["statement_date"], "date_basis": study["date_basis"],
            "raw_value": amount, "raw_unit": raw_unit, "unit": unit,
            "context": {"role": "FORECAST", "period": duration, "product_basis": product, "product_label": product},
        }))
    yield from rows


def configured_product_descriptions(bindings, editions, project, survey, timezone, cutoff, studies, *, pending):
    by_document = {edition["sha256"]: edition for edition in editions}
    by_capture = {(edition["sha256"], edition["receipt_sha256"]): edition for edition in editions}
    for pin in bindings:
        if pin["project_id"] != project.project_id:
            continue
        try:
            if "steady_state_production" in pin:
                sha = pin["source_sha256"]
                if edition := by_capture.get((sha, pin["receipt_sha256"])):
                    yield from steady_state_product_rows(pin, {sha: edition}, project, survey, timezone, cutoff, studies)
            elif "product_report" in pin:
                if "product" in pending:
                    yield from archived_study_product_rows(pin, survey, cutoff, studies)
                if "forecast_annual_output" in pending and "annual_rate" in pin:
                    yield from archived_study_rate_rows(pin, survey, cutoff, studies)
            else:
                if "product" in pending:
                    yield from product_description_rows(pin, by_document, project, survey, timezone, cutoff, studies)
                if "staged_production" in pin and "forecast_annual_output" in pending:
                    yield from staged_product_rate_rows(pin, by_document, project, survey, timezone, cutoff, studies)
        except (OSError, KeyError, ValueError, DocumentError, IntegrityError):
            continue


def _envelope_study_context(pin, edition, document, proofs, project, survey, cutoff):
    """Confirm a completed-study context independently of the guide's forecast."""
    digest, key = edition["sha256"], edition["source_key"]
    decision = evaluate_temporal(
        source_sha256=digest, cutoff=cutoff, observation_role="DOCUMENT",
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs,
    )
    if decision.status != "ELIGIBLE" or not same_registered_issuer(pin["issuer"], project.developer):
        return None
    page = pin["page"]
    bind_native_quote(document, key, page, pin["issuer"], "STUDY_PROJECT_ISSUER")
    subject = bind_native_quote(document, key, page, pin["project_quote"], "STUDY_PROJECT_IDENTITY")
    if not re.match(rf"^{re.escape(project.name)}\b", subject.quote, re.I):
        return None
    if not re.match(r"^Project Status Feasibility Study [–—-] completed\b", pin["status"]["quote"], re.I):
        return None
    with open_table_geometry(survey.cas.read(digest), "pymupdf") as reader:
        status = study_region(reader, page, pin["status"])
        mine_life = study_region(reader, page, pin["mine_life"])
    throughput = bind_native_quote(document, key, page, pin["throughput_quote"], "STUDY_ORE_THROUGHPUT")
    product = bind_native_quote(document, key, page, pin["product_quote"], "STUDY_SALEABLE_PRODUCT")
    if not re.search(r"\bHMC\b", product.quote):
        return None
    return {"sha256": digest, "receipt_sha256": edition["receipt_sha256"], "url": edition["final_url"],
            "decision_id": decision.decision_id, "status": status, "mine_life": mine_life, "throughput": throughput.to_dict(),
            "product": product.to_dict()}


def _same_envelope_dimensions(guide, report):
    for (guide_pattern, study_pattern), actual, checked in zip(_ENVELOPE_DIMENSIONS, guide, report, strict=True):
        left = re.fullmatch(guide_pattern, actual["quote"], re.I)
        right = re.match(study_pattern, checked["quote"], re.I)
        if not left or not right or Decimal(left[1].replace(",", "")) != Decimal(right[1].replace(",", "")):
            return False
    return True


def reported_shipment_anchor(document, edition, shipment, annual, product):
    """Bind the annual scenario's named product to an outbound processing route."""
    if shipment["page"] != annual["page"]:
        return None
    movement = _OUTBOUND_PROCESSING.fullmatch(shipment["quote"])
    abbreviation = re.search(r"\(([A-Z][A-Z0-9]{1,9})\)$", product)
    if not movement or not abbreviation or movement["material"] != abbreviation[1]:
        return None
    if not re.search(rf"\({re.escape(abbreviation[1])}\)$", annual["quote"]):
        return None
    try:
        return bind_native_quote(document, edition["source_key"], shipment["page"], shipment["quote"],
                                 "STUDY_OUTBOUND_PRODUCT")
    except DocumentError:
        return None


def reported_production_envelope(pin, editions, project, survey, timezone, cutoff, *, shipment=None):
    """Read a separately reported annual limit while preserving its study and time roles."""
    guide, study = pin["guide"], pin["study_context"]
    if (guide["source_sha256"] == study["source_sha256"] or guide["project_id"] != project.project_id
            or not {guide["source_sha256"], study["source_sha256"]} <= editions.keys()):
        return
    upper_edition, report, upper_proofs = _bound_forecast_document(guide, editions, project, survey, timezone)
    study_edition, study_report, study_proofs = _bound_forecast_document(study, editions, project, survey, timezone)
    result = review_captured_production_scenario(report, upper_edition, guide, upper_proofs, cutoff, project.name)
    if result["status"] != "VERIFIED_SHADOW":
        return
    context = _envelope_study_context(study, study_edition, study_report, study_proofs, project, survey, cutoff)
    if not context:
        return
    with open_table_geometry(survey.cas.read(upper_edition["sha256"]), "pymupdf") as reader:
        throughput = study_region(reader, guide["statement"]["page"], guide["throughput"])
        life = study_region(reader, guide["statement"]["page"], guide["mine_life"])
    if not _same_envelope_dimensions((throughput, life), (context["throughput"], context["mine_life"])):
        return
    temporal = result["temporal_decision"]
    day = temporal["earliest_proven_public_date"]
    for field, value, origin, source, fields in forecast_display_rows(upper_edition, guide, result, day):
        proof = {**source, "published_at": "", "metadata": {
            **source["metadata"], "rule": _REPORTED_ENVELOPES, "capture_sha256": upper_edition["receipt_sha256"],
            "temporal_decision_id": temporal["decision_id"], "public_by": day,
            "study_context": context, "guide_throughput": throughput, "guide_mine_life": life,
        }}
        if field == "product":
            anchor = reported_shipment_anchor(report, upper_edition, shipment, source, value) if shipment else None
            if anchor:
                proof.update(page=anchor.page, locator=anchor.locator, quote=anchor.quote)
                proof["metadata"].update(rule=_REPORTED_SHIPMENTS, annual_product_anchor=result["evidence"][0])
                yield field, value, origin, proof, {
                    **fields, "date_basis": "ARCHIVED_CAPTURE_UPPER_BOUND",
                    "context": {**fields["context"], "period": "Planned concentrate shipment for further processing"},
                }
        else:
            label, _ = forecast_display_labels(guide["scenario"])
            yield field, value, origin, proof, {
                **fields, "date_basis": "ARCHIVED_CAPTURE_UPPER_BOUND",
                "context": {**fields["context"], "product_label": label},
            }


def _configured_shipments(profile):
    if profile is None:
        return {}
    if profile["schema"] != _REPORTED_SHIPMENTS:
        raise ValueError("Unsupported reported product shipment schema")
    records = profile["records"]
    index = {(pin["project_id"], pin["source_sha256"]): pin["shipment"] for pin in records}
    if len(index) != len(records):
        raise ValueError("Duplicate reported product shipment source")
    return index


def configured_study_projections(inputs, sources, registry, survey, timezone, cutoff):
    """Project separately verified study editions and their engineering evidence."""
    configured = inputs.get("census_alternative_study_editions_v1")
    if configured is not None:
        if configured["schema"] != "census-alternative-study-editions-v1":
            raise ValueError("Unsupported alternative Census study edition schema")
        cases = inputs["production_forecast_bindings_v12"]["cases"]
        for pin in configured["records"]:
            pid = pin["project_id"]
            try:
                facts = tuple(alternative_study_facts(pin, cases, registry[pid], survey, timezone, cutoff))
            except (FileNotFoundError, DocumentError):
                continue
            for fact in facts:
                yield pid, fact
    envelopes = inputs.get("census_reported_production_envelopes_v1")
    if envelopes is not None:
        if envelopes["schema"] != _REPORTED_ENVELOPES:
            raise ValueError("Unsupported reported production envelope schema")
        shipments = _configured_shipments(inputs.get("census_reported_product_shipments_v1"))
        for pin in envelopes["cases"]:
            guide = pin["guide"]
            pid = guide["project_id"]
            editions = {edition["sha256"]: edition for edition in sources.get(pid, ())}
            try:
                facts = tuple(reported_production_envelope(
                    pin, editions, registry[pid], survey, timezone, cutoff,
                    shipment=shipments.get((pid, guide["source_sha256"])),
                ))
            except (OSError, DocumentError, IntegrityError, ValueError):
                continue
            for fact in facts:
                yield pid, fact
    historical = inputs["census_historical_study_releases_v1"]
    scoped = {(pid, e["sha256"]): e for pid, editions in sources.items() for e in editions}
    for pid, edition, case, result, day, links in historical_forecast_cases(
        historical["bindings"], scoped, registry, survey, timezone, cutoff,
    ):
        for fact in forecast_display_rows(
            edition, case, result, day, historical_scope_alias=links["historical_scope_alias"],
            temporal_decision_id=result["temporal_decision"]["decision_id"],
        ):
            yield pid, fact
    layouts = {"sold_products": sold_product_rows, "annual_product_table": annual_product_rows}
    products = {(pin["project_id"], pin["report"]["source_sha256"]): pin
                for pin in historical.get("reported_results", ()) if layouts.keys() & pin.keys()}
    for pid, _, day, _, scope, study in reported_study_facts(products.values(), registry, survey, timezone, cutoff):
        sha = study["sha256"]
        try:
            document = survey.cache.pdf(survey.cas.read(sha), sha)
            pin = products[pid, sha]
            facts = tuple(fact for key, read in layouts.items() if key in pin
                          for fact in read(document, study, scope, day, pin[key]))
        except (OSError, ValueError, DocumentError):
            continue
        for fact in facts:
            yield pid, fact


# Public entry points for evidence-bound Census readback.
CONCENTRATE_OUTPUT = _CONCENTRATE_OUTPUT
