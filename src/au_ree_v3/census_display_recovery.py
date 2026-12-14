"""Project source-bound display facts from the current, exact Census input cohort."""

from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
from urllib.parse import urlsplit
import json
import re

from .census_display_evidence import display_temporal, normalized_title_reference, restored_display_edition, source_anchor, tenement_references
from .census_forecast_display import forecast_display_rows
from .census_heavy_mineral_context import heavy_mineral_context
from .census_historical_studies import linked_study_release, selected_study
from .census_issuer_contacts import published_contact_websites
from .census_jorc_tenements import reviewed_issuer_title_anchors
from .census_metadata import public_source_url
from .census_public_disclosures import dated_frozen_asx_disclosure, supplemental_display_editions
from .contracts import canonical_json
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .development import DATED_STUDY_POLICY_V2, STUDY_STAGES, study_results_released
from .documents import DocumentError
from .exchange_listing import canonical_issuer_name
from .issuer_status import discover_named_project_witnesses, index_scope_aliases
from .issuer_publication import PUBLICATION_SCHEMA, verify_publisher_edition
from .native_table_discovery import is_measured_indicated_label
from .normalization import exact_unit_exponent, reported_interval
from .resource_statement_qualifiers import bind_statement_qualifiers, qualify_table_class, reported_cutoff_values, resource_area_caption_cutoff, whole_project_resource_basis
from .resource_statement_text import (
    explicitly_unapplied_cutoff, is_mineral_resource_statement, original_resource_quote, registered_resource_scope,
)
from .resource_table_binding import candidate_header_role, candidate_header_unit, column_spans_overlap, layout_line_spans
from .sources import validate_edition_proofs

_METHOD = "census-display-original-facts-v1"
_WEBSITE = re.compile(r"(?<![@.\w/])(?:https?://|www\.)[a-z\d.-]+\.[a-z]{2,}(?=\s|[/:.,;)\]]|$)", re.I)
_CORPORATE_SITE = re.compile(r"(?:\b(?:company[’']s|our)\s+(?:corporate\s+)?website\b|\bwebsite\s*:|"
                             r"\bfor further information on the company and its projects visit\b)", re.I)
_DATE = r"(?:(?:Q[1-4]|H[12]|early|mid|late)[ -]?|(?:the )?(?:first|second) half of )?20\d{2}"
_DATE_WINDOW = rf"{_DATE}(?:\s*(?:[/–—-]|\bto\b)\s*{_DATE})?"
_INCOMPLETE_DATE_WINDOW = r"(?!\s*(?:[/–—-]|\bto\b|\bor\b)\s*(?:$|\d|[QH][1-4]|FY\s*\d))"
_START = re.compile(
    rf"\b(?:(?:(?:fi|ﬁ)rst (?:commercial )?(?:production|products? produced)|"
    rf"project production commencement)\s*(?:[:–—-]|(?:targeted|expected|scheduled|planned)(?:\s+(?:in|for|from))?)"
    rf"\s*(?P<after>{_DATE_WINDOW})\b{_INCOMPLETE_DATE_WINDOW}|"
    rf"^(?P<before>{_DATE_WINDOW})\s*\(start of production\)\.?$)",
    re.I,
)
_TARGET_START_BOUND = re.compile(
    rf"(?:^|[.!?•]\s+)(?P<claim>targeting (?:fi|ﬁ)rst (?:commercial )?production (?P<bound>by {_DATE}))\b"
    r"(?!\s*(?:[/–—-]|\bor\b|\bto\b)\s*(?:\d|[QH][1-4])|\s+[QH][1-4]\b)",
    re.I,
)
_DATED_STUDY_NAME = re.compile(r"(.+?)\s+(?:PFS|DFS|BFS|Scoping Study)\s+\(20\d{2}\)", re.I)
_BASE_CASE_FIRST_PRODUCT = re.compile(
    rf"^The Base Case financial model assumes (?:construction commencing in {_DATE_WINDOW} and )?"
    rf"(?P<claim>first (?P<product>MREC|MREO) production and sales commencing in (?P<date>{_DATE_WINDOW}))\.",
    re.I,
)
_CLASSES = (
    (re.compile(r"Sub[- ]?total", re.I), "UNASSIGNED_SUBTOTAL", None),
    (re.compile(r"(?:ALL )?Indicated", re.I), "INDICATED_ONLY", "mi"),
    (re.compile(r"(?:(?:ALL|Total) )?Inferred", re.I), "INFERRED_ONLY", "inf"),
    (re.compile(r"(?:(?:Grand|Combined|Global) )?Totals?", re.I), "TOTAL", None),
)
_OXIDES = frozenset("la2o3 ceo2 pr6o11 nd2o3 sm2o3 eu2o3 gd2o3 tb4o7 dy2o3 ho2o3 er2o3 tm2o3 yb2o3 lu2o3 y2o3".split())
_FIELDS = {"ore_mt": "ore_mt", "grade": "treo_grade", "contained_treo_kt": "treo_kt"}
_UNITS = {"ore_mt": {"mt", "kt", "t"}, "grade": {"ppm", "%"}, "contained_treo_kt": {"kt", "t"}}
_DISPLAY_MASS = {"ore_mt": "Mt", "contained_treo_kt": "kt"}
_PRINTED_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_PRINTED_CELL = re.compile(_PRINTED_NUMBER)
_INFERRED_PAIR = re.compile(
    rf"\bInferred Mineral Resources?\s+of\s+(?P<mass>{_PRINTED_NUMBER})\s*Mt\s*@\s*"
    rf"(?P<grade>{_PRINTED_NUMBER})\s*(?P<unit>ppm|%)\s*TREO\b(?!\s*[-−–])", re.I,
)
_OXIDE_CONTINUED = re.compile(r"(?:summary of )?global mineral resources?\s+continued", re.I)
_GLOBAL_RESOURCE = re.compile(
    r"\b(?:(?:global|combined) mineral resources?|"
    r"mineral resource(?: estimate)?\s*[–—:-]\s*(?:global|combined)\b)", re.I,
)
_BARE_RESOURCE = re.compile(r"(?:updated\s+\w+\s+20\d\d\s+)?mineral resources?(?: estimate| statement)?", re.I)
_TABLE_BOUNDARY = re.compile(r"^\s*(?:(?:table|figure)\s+\d|(?:notes?|competent person)\b)", re.I)
_RESOURCE_HEADER = re.compile(r"\b(?:classification|resource category)\b.*\b(?:tonnage|tonnes)\b", re.I)
_SPLIT_MASS = {"million": "Mt", "thousand": "kt"}
_AREA_PAIR = re.compile(r"(\d+)\s*(?:&|and|[-–])\s*(\d+) resource scope", re.I)
_AREA_LABEL = re.compile(r"(\d+)\s*(?:&|and|[-–])\s*(\d+)", re.I)
_NUMBERED_SCOPE = re.compile(r"(?P<label>\w+)s (?P<one>\d+) and (?P<two>\d+) resource scope", re.I)
_COMMODITY_SUFFIX = re.compile(r"\s+(?:heavy|light) rare earths? project$", re.I)
_NAMED_ESTIMATE = re.compile(
    r"\bMineral Resource Estimate\s+(?:is reported\b|in accordance with the JORC\s*\(20\d\d\)\s+Code$)", re.I,
)

def _plain(value):
    return " ".join(value.split())

def _key(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold())

def _issuer_matches(name, host):
    words = canonical_issuer_name(name).split()
    words = ["mt" if word == "mount" else word for word in words]
    core = [word for word in words if word not in {"limited", "ltd", "nl", "pty", "plc", "resources", "metals", "mines", "minerals",
                                                 "technology", "corporation", "rare", "earths"}]
    label = host.removeprefix("www.").split(".", 1)[0].lower()
    return bool(core and len(label) >= 3 and (
        label == _key("".join(words)) or label.endswith("ltd") and label[:-3] == _key("".join(core))
        or any(len(_key(word)) >= 3 and label.startswith(_key(word)) for word in core)
    ))

def _issuer_contact(project, host, lines):
    domain = host.removeprefix("www.").casefold()
    mail = re.compile(rf"(?<![\w.])([\w.+-]+)@{re.escape(domain)}(?![\w.-])", re.I)
    if any(_issuer_matches(project.developer, m[1]) for line in lines for m in mail.finditer(line)):
        return True
    if not (ticker := getattr(project, "listing_code", None)):
        return False
    stock = re.compile(rf"\bASX\s*[:–-]\s*{re.escape(ticker)}\b", re.I)
    label = domain.split(".", 1)[0]
    return label in {ticker.casefold(), f"{ticker.casefold()}-au"} and any(stock.search(line) for line in lines)


def exact_display_editions(editions, survey, timezone, cutoff):
    """Verify immutable source bytes and temporal proof once for the display batch."""
    checked = {}
    for group in editions.values():
        for edition in group:
            capture, digest = edition["receipt_sha256"], edition["sha256"]
            if capture in checked or edition["kind"] != "pdf" or not survey.cas.path(digest).is_file():
                continue
            try:
                proofs = validate_edition_proofs(survey.cas, edition, timezone)
                published = {p.public_on for p in proofs if p.kind == "PUBLISHER_EDITION_RECORD"}
                publication = edition["publication_date"] or (next(iter(published)) if len(published) == 1 else None)
                temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff, publication_date=publication,
                                             observation_role="DOCUMENT",
                                             acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs)
            except (OSError, ValueError, TypeError):
                continue
            if temporal.status == "ELIGIBLE":
                checked[capture] = temporal
    return checked


def recovered_display_editions(editions, survey, timezone, cutoff, qualified, intakes):
    """Fill missing publisher-time evidence independently of exact capture eligibility."""
    checked = {}
    if not intakes:
        return checked
    for edition in (e for group in editions.values() for e in group):
        receipt, digest = edition["receipt_sha256"], edition["sha256"]
        if (getattr(qualified.get(receipt), "publication_date", None) or receipt in checked
                or edition["kind"] != "pdf" or not survey.cas.path(digest).is_file()):
            continue
        try:
            restored, proofs = restored_display_edition(edition, intakes, survey.cas, timezone)
            if not restored:
                continue
            temporal = evaluate_temporal(source_sha256=digest, cutoff=cutoff,
                                         publication_date=proofs[0].public_on,
                                         reported_publication_date=edition["publication_date"],
                                         observation_role="DOCUMENT", acquired_at=restored["acquired_at"], evidence=proofs)
        except (OSError, ValueError, TypeError):
            continue
        if temporal.status == "ELIGIBLE":
            checked[receipt] = restored["receipt_sha256"], temporal
    return checked


def display_editions(sources, publications, survey, registry, timezone, cutoff, intakes, bundle=None):
    """Join per-edition recapture proofs to the display view only."""
    qualified = exact_display_editions(sources, survey, timezone, cutoff)
    recovered = recovered_display_editions(sources, survey, timezone, cutoff, qualified, intakes)
    for receipt, (_, temporal) in recovered.items():
        qualified[receipt] = temporal
    view = defaultdict(list)
    for pid, editions in sources.items():
        for edition in editions:
            key = pid, edition["sha256"]
            if restored := recovered.get(edition["receipt_sha256"]):
                reference, temporal = restored
                edition = {**edition, "display_recapture_sha256": reference,
                           "display_recapture_decision_id": temporal.decision_id}
                witness = None
                if len(edition["project_ids"]) > 1 and (doc := survey.document(edition["sha256"])):
                    witness = next(discover_named_project_witnesses(doc, edition["source_key"], registry[pid]), None)
                agreed_date = publications.get(key, temporal.publication_date) == temporal.publication_date
                if agreed_date and (len(edition["project_ids"]) == 1 or witness):
                    edition["display_announcement_recapture"] = True
                    edition["display_announcement_scope"] = witness
                    publications.setdefault(key, temporal.publication_date)
            elif key not in publications and (derived := dated_frozen_asx_disclosure(edition, registry[pid], survey, timezone, cutoff)):
                edition = derived
            view[pid].append(edition)
    more, more_temporal, dates = supplemental_display_editions(bundle, survey, registry, timezone, cutoff)
    qualified.update(more_temporal)
    for pid, editions in more.items():
        existing = {e["sha256"] for e in view[pid] if display_temporal(qualified, e)}
        for edition in editions:
            sha = edition["sha256"]
            day = dates[pid, sha]
            earlier = publications.get((pid, sha))
            if earlier and earlier != day:
                continue
            publications[pid, sha] = day
            if sha not in existing or not earlier:
                view[pid].append(edition)
                existing.add(sha)
    return view, qualified


def public_studies(project, edition, survey, temporal, scope_profile=None):
    """Read an explicitly released study in a scope-bearing original cover statement."""
    document = survey.document(edition["sha256"])
    day = temporal.publication_date
    if not document:
        return
    if linked := linked_study_release(project, edition, document, temporal, scope_profile):
        stage, published, scope, witnesses = linked
        yield stage, published, scope, source_anchor(edition, **witnesses)
    if not day:
        return
    for witness in discover_named_project_witnesses(document, edition["source_key"], project, max_pages=3):
        quote, page = witness["quote"], witness["page"]
        stages = [s for s in sorted(STUDY_STAGES) if study_results_released(s, quote, policy=DATED_STUDY_POLICY_V2)]
        if len(stages) == 1:
            stage, = stages
            proof = source_anchor(edition, page=page, quote=quote, locator=f"PDF page {page}",
                                  published_at=day, temporal_decision_id=temporal.decision_id, rule=_METHOD)
            yield stage, day, witness["scope"], proof


def issuer_websites(project, edition, survey, temporal, *, after_cover=False):
    """Bind a corporate domain printed by a matching legal entity in the issuer document."""
    for site in edition.get("display_archived_rns_issuer_sites", ()):
        url = public_source_url(site["url"])
        if url and _issuer_matches(project.developer, urlsplit(url).hostname.removeprefix("investors.")):
            yield url, source_anchor(edition, quote=site["quote"], locator=site["locator"],
                published_at=temporal.publication_date, issuer_link_introduction=site["introduction"],
                temporal_decision_id=temporal.decision_id, rule="census-archived-rns-issuer-hub-v1")
    name = canonical_issuer_name(project.developer)
    if not name or " & " in name:
        return
    name = name.removesuffix(" ltd").removesuffix(" nl").removesuffix(" plc")
    if len(name) < 3:
        return
    # Allow an omitted legal suffix; issuer name and corporate site must both be in the cover.
    pattern = re.compile(r"(?<!\w)" + r"[\s.,]+".join(map(re.escape, name.split())) + r"(?!\w)", re.I)
    pages = survey.pages(edition["sha256"])
    selected, first = (pages[3:], 4) if after_cover else (pages[:3], 1)
    for page, native in enumerate(selected, first):
        lines = [_plain(line) for line in native.splitlines()]
        issuer = next((line for line in lines if pattern.search(line)), "")
        if not issuer:
            continue
        for line_no, line in enumerate(lines, 1):
            for match in _WEBSITE.finditer(line):
                if after_cover and not (_CORPORATE_SITE.search(line[:match.start()]) or match[0] == line):
                    continue
                url = match[0] if "://" in match[0] else "https://" + match[0]
                host = urlsplit(url).hostname
                if not host or not public_source_url(url):
                    continue
                if not (_issuer_matches(project.developer, host) or _issuer_contact(project, host, lines)):
                    continue
                proof = source_anchor(edition, page=page, quote=line, locator=f"PDF page {page}, line {line_no}",
                                      published_at=temporal.publication_date or "", issuer_quote=issuer,
                                      temporal_decision_id=temporal.decision_id, rule=_METHOD)
                yield url, proof


def issuer_backmatter_websites(project, editions, survey, eligible):
    """Look beyond covers only for temporally eligible corporate contact references."""
    exact = [(edition, temporal) for edition in editions.values()
             if (temporal := display_temporal(eligible, edition)) and temporal.status == "ELIGIBLE"]
    existing = [(url, proof) for edition, temporal in exact
                for url, proof in issuer_websites(project, edition, survey, temporal, after_cover=True)]
    if existing:
        yield from existing
    else:
        for edition, temporal in exact:
            yield from published_contact_websites(project, edition, survey, temporal,
                                                 matches_issuer=lambda host: _issuer_matches(project.developer, host))


def shared_issuer_websites(projects, registered, registry_sha):
    """Apply a uniquely witnessed corporate site to projects with the same issuer registration."""
    groups = defaultdict(list)
    for pid, project in registered.items():
        issuer = canonical_issuer_name(project.developer)
        if issuer and project.listing_code:
            groups[issuer, project.listing_code].append(pid)
    for ids in groups.values():
        witnessed = {}
        for pid in ids:
            for item in projects[pid]["cells"]["issuer_website"]["entries"]:
                if item["origin"] == "ORIGINAL_ISSUER_REFERENCE":
                    host = urlsplit(item["value"]).hostname.removeprefix("www.")
                    witnessed[host] = pid, item
        if len(witnessed) != 1:
            continue
        source_id, item = next(iter(witnessed.values()))
        for pid in ids:
            if not projects[pid]["cells"]["issuer_website"]["entries"]:
                proof = item["evidence"]
                yield pid, {**item, "evidence": {**proof, "metadata": {**proof["metadata"],
                    "issuer_reference_project_id": source_id, "project_registry_sha256": registry_sha}}}


def _schedule_end_line(lines, index, quote):
    return next((end + 1 for end in range(index, min(index + 3, len(lines)))
                 if len(" ".join(lines[index:end + 1])) >= len(quote)), index + 1)


def _base_case_start_tokens(lines, index, forecast):
    scenario = forecast.get("context", {})
    if scenario.get("scenario") != "BASE_CASE_LIFE_OF_MINE_AVERAGE":
        return
    text = " ".join(lines[index:index + 3])
    match = _BASE_CASE_FIRST_PRODUCT.match(text)
    if not match or scenario.get("product_basis") != f'CONTAINED_TREO_IN_{match["product"].upper()}':
        return
    yield match["date"], match["claim"], match[0], _schedule_end_line(lines, index, match[0])


def _planned_start_tokens(lines, index, forecast):
    line = lines[index]
    for match in _START.finditer(line):
        yield match["after"] or match["before"], match[0], line, index + 1
    yield from _base_case_start_tokens(lines, index, forecast)
    asset = _DATED_STUDY_NAME.fullmatch(forecast["scope"])
    if not asset:
        return
    # Retain a wrapped target only when its own sentence names the study asset.
    for match in _TARGET_START_BOUND.finditer(line):
        tail = " ".join(lines[index:index + 3])[match.end():]
        sentence = re.split(r"(?<=[.!?])\s+", tail, maxsplit=1)[0]
        if not re.search(rf"(?<!\w){re.escape(asset[1])}(?!\w)", sentence, re.I):
            continue
        quote = line[:match.end()] + sentence
        end_line = _schedule_end_line(lines, index, quote)
        yield match["bound"], match["claim"], quote, end_line


def planned_production_dates(forecasts, scoped, survey, eligible):
    """Bind an explicit schedule clause to the same verified production study."""
    results = defaultdict(list)
    for context in forecasts:
        sha = context["evidence"]["sha256"]
        source = scoped.get(sha)
        temporal = display_temporal(eligible, source) if source else None
        if not temporal or temporal.status != "ELIGIBLE" or len(source["project_ids"]) != 1:
            continue
        for page, native in enumerate(survey.pages(sha), 1):
            lines = tuple(map(_plain, native.splitlines()))
            for index in range(len(lines)):
                for token, trigger, quote, end in _planned_start_tokens(lines, index, context):
                    line = index + 1
                    locator = f"line {line}" if line == end else f"lines {line}-{end}"
                    proof = source_anchor(source, page=page, quote=quote, locator=f"PDF page {page}, {locator}",
                                          published_at=context["statement_date"], trigger=trigger, role="ENGINEERING_PLAN",
                                          temporal_decision_id=temporal.decision_id, rule=_METHOD)
                    results[sha, context["scope"], context["statement_date"]].append((token, proof))
    for (sha, study, day), rows in sorted(results.items()):
        tokens = {re.sub(r"\s+", " ", token.casefold()) for token, _ in rows}
        if len(tokens) == 1:
            token, proof = rows[0]
            yield token, study, day, proof


def _context(roles, key):
    witness = roles.get(key, {})
    return witness.get("value") if witness.get("status") == "BOUND" else None


def _native_context_key(item):
    meta = item["evidence"]["metadata"]
    return canonical_json([item["category"], item["basis"], meta["cutoff"], meta["material"]])


def _distinct_readback(field, candidates):
    if field == "tenements":
        identity = lambda item: item["evidence"]["metadata"]["native_title"]
    elif field == "issuer_website":
        identity = lambda item: urlsplit(item["value"]).hostname.removeprefix("www.")
    elif field.startswith("mre_"):
        identity = lambda item: item["value"]
    else:
        identity = lambda item: canonical_json([item["value"], item["unit"], _native_context_key(item)])
    if field.startswith("el_"):
        total = [item for item in candidates if item["category"] == "TOTAL"
                 and re.search(r"\b(?:global|total) mineral resource", item["scope"], re.I)]
        if total:
            candidates = total
        elif any(item["category"] == "TOTAL" for item in candidates):
            # A classified value from the same printed grid is not a separate
            # project-wide oxide estimate.
            signatures = {_oxide_grid_context(item) for item in candidates if item["category"] == "TOTAL"}
            candidates = [item for item in candidates if item["category"] == "TOTAL"
                          or _oxide_grid_context(item) not in signatures]
        identity = lambda item: canonical_json([item["value"], item["unit"], item["basis"], item["category"]])
    if field == "tenements":
        order = lambda item: (item.get("statement_date", ""), canonical_json(item))
    else:
        order = lambda item: (bool(item["evidence"].get("published_at")), canonical_json(item))
    distinct = {identity(item): item for item in sorted(candidates, key=order)}
    if field.startswith(("inf_", "mi_")) and len(distinct) > 1:
        return _more_complete_measurement(tuple(distinct.values()))
    return tuple(distinct.values()) if len(distinct) == 1 or field == "tenements" else ()


def select_readback_items(field, candidates):
    """Recover a project-wide row when the same reports also contain component totals."""
    items = _distinct_readback(field, candidates)
    if items or not field.startswith(("el_", "inf_", "mi_", "mre_")):
        return items
    global_items = [item for item in candidates if (_GLOBAL_RESOURCE.search(item["scope"])
                    or item["evidence"].get("metadata", {}).get("whole_project_basis"))
                    and (not field.startswith("el_") or item["category"] == "TOTAL")]
    return _distinct_readback(field, global_items)


def _oxide_grid_context(item):
    proof = item["evidence"]
    meta = proof["metadata"]
    return canonical_json([proof["sha256"], proof["page"], item["scope"], meta["cutoff"], meta["material"]])


def _more_complete_measurement(items):
    # An unqualified repeat of the same printed number does not negate a source
    # that reports an explicit qualifier. Conflicting explicit qualifiers do.
    if len({(item["value"], item["unit"], item["basis"], item["category"]) for item in items}) != 1:
        return ()
    def context(item):
        return item["evidence"]["metadata"]
    witnesses = [{canonical_json(qualifier) for item in items if (qualifier := context(item)[key]) is not None}
                 for key in ("cutoff", "material")]
    if any(len(group) > 1 for group in witnesses):
        return ()
    return (max(items, key=lambda item: (sum(context(item)[k] is not None for k in ("cutoff", "material")),
                                        bool(item["statement_date"]), canonical_json(item))),)


def inferred_mass_companion(document, row, caption):
    """Bind an orphan mass only when the neighboring original prose prints the exact inferred pair."""
    grades = [cell for cell in row.cells
              if cell.variable == "grade" and cell.chemical_basis == "TREO" and cell.raw_rounding_interval]
    if len(grades) != 1 or any(cell.variable == "ore_mt" for cell in row.cells):
        return None
    anchor = caption[0]
    if anchor.physical_page != row.physical_page or anchor.line >= row.row_line:
        return None
    grade, = grades
    lines = document.locate(row.physical_page).text.splitlines()
    candidates = []
    for n in range(max(1, anchor.line - 10), anchor.line):
        quote = _plain(lines[n - 1])
        match = _INFERRED_PAIR.search(quote)
        if not match or match["unit"].casefold() != grade.unit.casefold():
            continue
        if reported_interval(match["grade"])[0] != reported_interval(grade.value.text)[0]:
            continue
        mass, lower, upper = reported_interval(match["mass"])
        orphan = [c for c in row.cells if c.variable is None and c.header is None
                  and reported_interval(c.value.text)[0] == mass]
        if len(orphan) == 1:
            candidates.append((n, quote, match["mass"], (format(lower, "f"), format(upper, "f"))))
    return candidates[0] if len(candidates) == 1 else None


def _continuation_rows(lines, page, start, headers):
    result = {}
    for index in range(start, min(start + 8, len(lines) + 1)):
        label, *cells = layout_line_spans(lines[index - 1], page, index, disjoint=True) or (None,)
        if label is None or not cells:
            break
        if (len(cells) != len(headers) or any(not _PRINTED_CELL.fullmatch(cell.text) for cell in cells)
                or not all(_continuation_lane(cell, headers) == [pos] for pos, cell in enumerate(cells))):
            return {}
        result[label.text.casefold()] = (index, cells)
    return result


def _continuation_lane(cell, headers):
    return [i for i, heading in enumerate(headers)
            if max(cell.start_column, heading.start_column) - min(cell.end_column, heading.end_column) <= 2]


def continued_oxide_cells(document, row, scope):
    """Read the explicitly continued panel of the same printed global resource table."""
    if not re.search(r"\bglobal mineral resource\b", scope, re.I):
        return
    page = row.physical_page
    lines = document.locate(page).text.splitlines()
    for idx in range(row.row_line + 1, min(row.row_line + 9, len(lines))):
        text = lines[idx - 1].strip()
        if not text:
            continue
        if not _OXIDE_CONTINUED.fullmatch(text):
            return
        heading, unit_line = idx + 1, idx + 3
        if unit_line >= len(lines):
            return
        header = layout_line_spans(lines[heading - 1], page, heading, disjoint=True)
        units = layout_line_spans(lines[unit_line - 1], page, unit_line, disjoint=True)
        if (len(header) < 4 or len(header) != len(units)
                or [header[0].text.casefold(), lines[idx + 1].strip().casefold(), units[0].text.casefold()]
                != ["mineral", "resource", "category"]):
            return
        if any(unit.text.casefold() != "ppm" or not column_spans_overlap(unit, label)
               for label, unit in zip(header[1:], units[1:])):
            return
        rows = _continuation_rows(lines, page, unit_line + 1, header[1:])
        primary = layout_line_spans(lines[row.row_line - 1], page, row.row_line, disjoint=True)[0].text.casefold()
        if not {"measured", "indicated", "inferred", primary} <= rows.keys():
            return
        index, values = rows[primary]
        for label, unit, value in zip(header[1:], units[1:], values):
            role = candidate_header_role(label.text, unit.text)
            if role and role[0].removesuffix("_ppm") in _OXIDES:
                yield role, value, label, unit, lines[index - 1].strip(), text
        return


def _split_mass_scale(item):
    """Keep a printed scale split over adjacent native header tiers."""
    tiers = item.header_tiers
    if item.variable != "ore_mt" or item.unit != "t" or len(tiers) != 2:
        return item
    above, below = tiers
    prefix = above.text.casefold().split()[-1]
    if below.text.casefold().split()[-1] == "tonnes" and prefix in _SPLIT_MASS and above.line < below.line:
        return replace(item, unit=_SPLIT_MASS[prefix])
    return item


def _measurement_items(row, tag, material):
    for item in row.cells:
        item = _split_mass_scale(item)
        variable, unit = item.variable, (item.unit or "").casefold()
        if not item.header or not item.raw_rounding_interval or not variable:
            continue
        if variable in _FIELDS and tag and unit in _UNITS[variable]:
            compatible_grade = variable != "grade" or item.chemical_basis == "TREO"
            bound_scale = item.unit == _DISPLAY_MASS.get(variable, item.unit) or item.unit_label is not None
            if variable == "ore_mt" and unit == "t":
                bound_scale = item.unit_label is not None and re.search(r"^\(t\)$|\(t\)\s*$", item.unit_label.text)
            if compatible_grade and bound_scale:
                yield f"{tag}_{_FIELDS[variable]}", item
        species = variable.removesuffix("_ppm")
        if (species in _OXIDES and unit in {"ppm", "%"} and item.chemical_basis
                and item.chemical_basis.casefold() == species and (material or unit == "ppm")):
            yield f"el_{species}", item


def display_measurement(item):
    """Render the named Census mass unit with an exact decimal shift and raw precision."""
    return display_reported_measurement(item.variable, item.unit, item.value.text)


def display_reported_measurement(variable, source_unit, token):
    target = _DISPLAY_MASS.get(variable, source_unit)
    if target == source_unit:
        return token, target, None
    exponent = exact_unit_exponent(source_unit, target)
    point, _, _ = reported_interval(token)
    return format(point.scaleb(exponent), "f"), target, {
        "method": "exact-decimal-unit-transforms-v1", "from": source_unit, "to": target, "power_of_ten": exponent,
    }


def resource_subpanel(document, row, project, caption):
    """Find the named whole-deposit panel when a scoped table also prints subareas."""
    _, separator, name = project.name.partition(" — ")
    if not separator or caption[0].physical_page != row.physical_page or caption[0].line >= row.row_line:
        return None
    name = re.sub(r"\s+(?:resource )?scope$", "", name, flags=re.I)
    aggregate = re.compile(rf"{re.escape(name)}\s+Total", re.I)
    boundary = re.compile(r"^(?:Table\s+[\d.]+|Notes?:)", re.I)
    lines = document.locate(row.physical_page).text.splitlines()
    start = caption[-1].line + 1
    end = next((n for n in range(start, len(lines) + 1) if boundary.match(lines[n - 1].strip())), len(lines) + 1)
    matches = [(n, lines[n - 1].strip()) for n in range(start, end) if aggregate.fullmatch(lines[n - 1].strip())]
    if len(matches) == 1:
        return matches[0]
    return None


def classified_native_row(line, page, row):
    spans = layout_line_spans(line, page, row)
    if not spans:
        return None
    label = re.sub(r"\s*(?:[*†‡]+|\([a-z0-9]+\))$", "", spans[0].text, flags=re.I)
    if is_measured_indicated_label(label):
        return "MEASURED_INDICATED_TOTAL", "mi"
    if label.casefold() == "all" and len(spans) > 1:
        label += " " + spans[1].text
    if label.casefold() in {"total", "totals"} and len(spans) > 2 and spans[1].text.casefold() == "inferred":
        return "INFERRED_ONLY", "inf"
    return next(((category, tag) for pattern, category, tag in _CLASSES if pattern.fullmatch(label)), None)


def native_statement_scope(document, row, caption, project):
    """Use an explicit local scope declaration under an otherwise generic caption."""
    scope = registered_resource_scope({"caption_anchors": [part.to_dict() for part in caption]}, project)
    if not scope and (group := _NUMBERED_SCOPE.fullmatch(project.name.partition(" — ")[2])):
        return numbered_scope_total(document, row, caption, project.name.partition(" — ")[0], group)
    if scope or not _BARE_RESOURCE.fullmatch(" ".join(part.text for part in caption)):
        return scope
    if caption[-1].physical_page != row.physical_page or caption[-1].line >= row.row_line:
        return None
    page = row.physical_page
    lines = document.locate(page).text.splitlines()
    start = caption[-1].line + 1
    local = lines[start - 1:row.row_line - 1]
    if any(_TABLE_BOUNDARY.match(quote) for quote in local) or sum(bool(_RESOURCE_HEADER.search(q)) for q in local) > 1:
        return None
    aliases = index_scope_aliases(project) if " — " not in project.name else ()
    if aliases and (name := _COMMODITY_SUFFIX.sub("", project.name)) != project.name:
        aliases += (name,)
    witnesses = []
    for number in range(start, min(row.row_line, start + 12)):
        quote = lines[number - 1].strip()
        if classified_native_row(lines[number - 1], page, number):
            break
        # The printed declaration must identify the estimate itself. A reference
        # to a project in an introductory or navigation line cannot bind a table.
        if not _NAMED_ESTIMATE.search(quote):
            continue
        if any(re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", quote, re.I) for alias in aliases):
            named = original_resource_quote(document, page, quote)
        else:
            named = registered_resource_scope({"caption_anchors": [
                {"text": quote, "physical_page": page, "locator": f"PDF page {page}, line {number}"},
            ]}, project)
        if named:
            witnesses.append(named)
    return witnesses[0] if len(witnesses) == 1 else None


def numbered_scope_total(document, row, caption, parent, group):
    """Resolve a numbered scope only when the total covers precisely its registered members."""
    page, end = row.physical_page, row.row_line
    title = " ".join(part.text for part in caption)
    if (caption[-1].physical_page != page or caption[-1].line >= end
            or not re.search(rf"(?<!\w){re.escape(parent)}(?!\w)", title, re.I)
            or not is_mineral_resource_statement(title)):
        return None
    lines = document.locate(page).text.splitlines()
    if not re.match(r"^\s*Totals?\s{2,}", lines[end - 1], re.I):
        return None
    start = caption[-1].line + 1
    wanted = {f"{group['label']} {group[key]}".casefold() for key in ("one", "two")}
    members = set()
    for number in range(start, end):
        raw = lines[number - 1]
        if _TABLE_BOUNDARY.match(raw):
            return None
        spans = layout_line_spans(raw, page, number)
        if len(spans) < 2 or not any(_PRINTED_CELL.fullmatch(span.text) for span in spans[1:]):
            continue
        label = spans[0].text.casefold()
        if label not in wanted or label in members:
            return None
        members.add(label)
    if members != wanted:
        return None
    return original_resource_quote(document, page, " ".join(lines[caption[0].line - 1:end]))


def stacked_inferred_area(document, row, caption, project):
    """Bind a centred, multiline area label to its numeric row and stated class."""
    parent, _, suffix = project.name.partition(" — ")
    area = _AREA_PAIR.fullmatch(suffix)
    page, number = row.physical_page, row.row_line
    title = " ".join(part.text for part in caption)
    if (not area or caption[-1].physical_page != page or number < caption[-1].line + 4
            or not is_mineral_resource_statement(title)
            or not re.search(rf"\bInferred Mineral Resources?\s+at\s+{re.escape(parent)}(?!\w)", title, re.I)):
        return None
    lines = document.locate(page).text.splitlines()
    if number >= len(lines):
        return None
    above, centre, below = (layout_line_spans(lines[index - 1], page, index, disjoint=True)
                            for index in (number - 1, number, number + 1))
    if len(above) != 1 or len(below) != 1 or not centre or not _PRINTED_CELL.fullmatch(centre[0].text):
        return None
    label = _AREA_LABEL.fullmatch(below[0].text)
    if (not label or label.groups() != area.groups() or above[0].text.casefold() != parent.casefold()
            or max(above[0].end_column, below[0].end_column) >= centre[0].start_column
            or not column_spans_overlap(above[0], below[0])):
        return None
    headers = [part for index in range(caption[-1].line + 1, number - 1)
               for part in layout_line_spans(lines[index - 1], page, index, disjoint=True)
               if part.text.casefold() == "area" and column_spans_overlap(part, above[0])]
    if len(headers) != 1 or any(_TABLE_BOUNDARY.match(line) for line in lines[caption[-1].line:number + 1]):
        return None
    return original_resource_quote(document, page, " ".join(lines[caption[0].line - 1:number + 1]))


def unapplied_resource_cutoff(document, row):
    """Read an explicit statement that the printed resource estimate applied no cutoff."""
    page = row.physical_page
    for line in document.locate(page).text.splitlines()[row.row_line:row.row_line + 12]:
        quote = line.strip()
        if clause := explicitly_unapplied_cutoff(quote):
            return original_resource_quote(document, page, clause)
        if _TABLE_BOUNDARY.match(quote):
            return None
    return None


def _native_qualifier_facts(document, row, caption, qualifiers, edition, temporal, context,
                            estimate, cutoff, area_cutoff, area_caption):
    if estimate:
        witness = qualifiers["ESTIMATE_EFFECTIVE_DATE"]["witnesses"][0]
        proof = source_anchor(edition, page=witness["physical_page"], quote=witness["quote"],
                              locator=witness["locator"], temporal_decision_id=temporal.decision_id, rule=_METHOD)
        yield "mre_date", estimate["date"], proof, {**context, "date_basis": "ESTIMATE_EFFECTIVE_DATE"}
    if cutoff and qualifiers["CUTOFF"]["witnesses"]:
        witness = qualifiers["CUTOFF"]["witnesses"][0]
        proof = source_anchor(edition, page=witness["physical_page"], quote=witness["quote"],
                              locator=witness["locator"], temporal_decision_id=temporal.decision_id, rule=_METHOD)
        value = " ".join(x for x in (cutoff["operator"], cutoff["amount"], cutoff["unit"], cutoff["analyte"]) if x)
        yield "mre_cutoff", value, proof, context
    elif area_cutoff:
        proof = source_anchor(edition, page=caption[0].physical_page, quote=_plain(area_caption),
                              locator="; ".join(part.locator for part in caption),
                              temporal_decision_id=temporal.decision_id, rule=_METHOD)
        yield "mre_cutoff", f"> {area_cutoff['amount']} {area_cutoff['unit']} {area_cutoff['analyte']}", proof, context
    elif not cutoff and (witness := unapplied_resource_cutoff(document, row)):
        proof = source_anchor(edition, page=witness.page, quote=witness.text, locator=witness.locator,
                              temporal_decision_id=temporal.decision_id, rule=_METHOD)
        yield "mre_cutoff", "No cutoff applied", proof, context


def archived_rns_indicated_facts(edition, temporal):
    """Preserve the exact Indicated grade and mass with both native cutoff roles."""
    if resource := edition.get("display_archived_rns_indicated_resource"):
        scope = resource["scope"]
        proof = source_anchor(edition, **resource["statement"], published_at=temporal.publication_date,
                              temporal_decision_id=temporal.decision_id, rule="census-archived-rns-indicated-class-v1",
                              strict_classes=resource["classes"], cutoff=None, method_cutoffs=resource["mining_methods"],
                              material="WHOLE_ORE", table_scope=scope)
        statement_id = sha256(canonical_json([edition["sha256"], resource["classes"]["locator"]]).encode()).hexdigest()
        common = {"scope": scope, "statement_id": statement_id, "category": "INDICATED_ONLY"}
        yield "mi_ore_mt", resource["mass"], proof, {**common, "unit": "Mt", "raw_unit": "Mt", "basis": "ORE"}
        yield "mi_treo_grade", resource["grade"], proof, {**common, "unit": "ppm", "raw_unit": "ppm", "basis": "TREO"}


def scoped_resource_layout(document, row, caption, project):
    scope = native_statement_scope(document, row, caption, project)
    if scope:
        return scope, None
    area_scope = stacked_inferred_area(document, row, caption, project)
    return area_scope, area_scope


def record_resource_rule_row(records, document, row, binding, scope, proof, statement, category,
                             measurement, cutoff, material, class_metadata):
    if records is None:
        return None
    digest = proof["sha256"]
    witnesses = binding["table_witnesses"]
    witnesses.append({"physical_page": scope.page, "quote": scope.text, "locator": scope.locator,
                      "source_sha256": digest, "link_kind": "BOUND_PROJECT_SCOPE"})
    if whole := class_metadata.get("whole_project_basis"):
        witnesses.append({**whole, "physical_page": whole["page"], "source_sha256": digest})
    line = document.locate(row.physical_page, line=row.row_line).text
    record = {
        "scope": scope.text, "evidence": proof, "statement_id": statement, "category": category,
        "row_label": line[:min(item.value.start_column for _, item in measurement)].strip(),
        "page": row.physical_page, "row_locator": binding["row_locator"], "witnesses": witnesses,
        "roles": binding["roles"], "measurements": {}, "cutoff": cutoff, "material": material,
        "cover": _plain(document.pages[0])[:2500],
    }
    records.append(record)
    return record


def record_rule_measurement(record, field, item, value, proof, fields):
    if record is not None:
        record["measurements"][field] = {
            "value": value, "proof": proof, "fields": fields,
            "header": item.header.to_dict(), "tiers": [part.to_dict() for part in item.header_tiers],
        }


def native_resource_facts(project, edition, survey, temporal, *, rebinding_rows=None, discovered_rows=None):
    """Use classified native rows and explicitly bound oxide material and unit evidence."""
    yield from archived_rns_indicated_facts(edition, temporal)
    digest = edition["sha256"]
    document = survey.document(digest)
    yield from heavy_mineral_context(project, edition, temporal, document)
    for row in survey.native_rows(digest, include_classified=True) if discovered_rows is None else discovered_rows:
        caption = row.cells[0].caption
        scope, area_scope = scoped_resource_layout(document, row, caption, project)
        if not scope:
            continue
        line = document.locate(row.physical_page, line=row.row_line).text
        classification = ("INFERRED_ONLY", "inf") if area_scope else classified_native_row(line, row.physical_page, row.row_line)
        panel = resource_subpanel(document, row, project, caption)
        if panel and row.row_line <= panel[0]:
            continue
        headers = ()
        if row.strategy == "RESOURCE_CAPTION_BELOW_GRID" and re.match(r"\s*ALL\s+(?:Indicated|Inferred)\b", line, re.I):
            headers = tuple(item.header for item in row.cells if item.variable and item.header)
        try:
            (category, tag), class_metadata = qualify_table_class(document, row, caption, classification)
            if not category:
                continue
            class_metadata.update(whole_project_resource_basis(document, caption))
            binding = bind_statement_qualifiers(
                document, caption, physical_page=row.physical_page, row_line=row.row_line,
                row_text=line, reviewed=survey.date_candidates(digest), trailing_headers=headers,
                include_table_witnesses=rebinding_rows is not None,
            )
            qualifiers = binding["roles"]
        except (DocumentError, ValueError):
            continue
        if qualifiers["CUTOFF"]["status"] == "CONFLICT" or qualifiers["MATERIAL_BASIS"]["status"] == "CONFLICT":
            continue
        cutoff = _context(qualifiers, "CUTOFF")
        area_caption = " ".join(part.text for part in caption) if area_scope else ""
        area_cutoff = resource_area_caption_cutoff(area_caption)
        if cutoff and area_cutoff and cutoff != area_cutoff:
            continue
        cutoff = cutoff or area_cutoff
        scope_is_local = scope.locator not in "; ".join(part.to_dict()["locator"] for part in caption)
        if cutoff is None and scope_is_local and len(options := reported_cutoff_values(scope.text)) == 1:
            cutoff, = options
        material = _context(qualifiers, "MATERIAL_BASIS")
        measurement = tuple(_measurement_items(row, tag, material))
        if not measurement:
            continue
        statement = sha256(canonical_json([digest, row.physical_page, row.caption_line, row.row_line]).encode()).hexdigest()
        estimate = _context(qualifiers, "ESTIMATE_EFFECTIVE_DATE") or {}
        context = {"category": category, "scope": scope.text, "statement_date": estimate.get("date", "")}
        scope_proof = source_anchor(edition, page=scope.page, quote=scope.text, locator=scope.locator,
                                    published_at=temporal.publication_date or "",
                                    temporal_decision_id=temporal.decision_id, rule=_METHOD)
        rebinding_row = record_resource_rule_row(rebinding_rows, document, row, binding, scope, scope_proof,
                                                 statement, category, measurement, cutoff, material, class_metadata)
        yield "mre_status", "有 MRE（展示證據）", scope_proof, context
        yield "mre_scope", scope.text, scope_proof, context
        yield from _native_qualifier_facts(document, row, caption, qualifiers, edition, temporal, context,
                                           estimate, cutoff, area_cutoff, area_caption)
        for field, item in measurement:
            value, unit, conversion = display_measurement(item)
            proof = source_anchor(edition, page=row.physical_page, quote=_plain(line), locator=item.value.locator,
                                  published_at=temporal.publication_date or "", header=item.header.to_dict(),
                                  cutoff=cutoff, material=material, roles=qualifiers, table_scope=scope.text,
                                  earliest_proven_public_date=temporal.earliest_proven_public_date,
                                  temporal_decision_id=temporal.decision_id, rule=_METHOD, **class_metadata)
            if scope_is_local:
                proof["metadata"]["scope_witness"] = scope_proof
            if item.variable == "ore_mt" and item.unit_label and item.unit != candidate_header_unit(item.unit_label.text):
                proof["metadata"]["header_tiers"] = [part.to_dict() for part in item.header_tiers]
            extra = {"raw_value": item.value.text, "raw_unit": item.unit, "unit": unit,
                     "basis": item.chemical_basis or "", "category": category, "scope": scope.text,
                     "statement_date": estimate.get("date", ""), "statement_id": statement,
                     "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
                     "native_precision": item.raw_rounding_interval}
            if conversion:
                proof["metadata"]["unit_conversion"] = conversion
            if panel:
                proof["metadata"]["resource_subpanel"] = {"line": panel[0], "quote": panel[1]}
            record_rule_measurement(rebinding_row, field, item, value, proof, extra)
            yield field, value, proof, extra
        if tag == "inf" and (companion := inferred_mass_companion(document, row, caption)):
            n, quote, token, precision = companion
            proof = source_anchor(edition, page=row.physical_page, quote=quote,
                locator=f"PDF page {row.physical_page}, line {n}", published_at=temporal.publication_date or "",
                cutoff=cutoff, material=material, table_scope=scope.text, table_row=line.strip(),
                temporal_decision_id=temporal.decision_id, rule=_METHOD)
            yield "inf_ore_mt", token, proof, {**context, "unit": "Mt", "raw_value": token, "raw_unit": "Mt",
                "statement_id": statement, "native_precision": precision,
                "material": (material or {}).get("basis", "材料未另註 · 資源表原報")}
        if category == "TOTAL":
            for (variable, species), value, header, unit, quote, continuation in continued_oxide_cells(document, row, scope.text):
                _, low, high = reported_interval(value.text)
                proof = source_anchor(edition, page=value.physical_page, quote=quote, locator=value.locator,
                    published_at=temporal.publication_date or "", header=header.to_dict(), unit_anchor=unit.to_dict(),
                    continuation=continuation, cutoff=cutoff, material=material, table_scope=scope.text,
                    temporal_decision_id=temporal.decision_id, rule=_METHOD)
                yield f"el_{variable.removesuffix('_ppm')}", value.text, proof, {
                    **context, "basis": species, "unit": unit.text, "raw_unit": unit.text, "raw_value": value.text,
                    "statement_id": statement, "native_precision": (format(low, "f"), format(high, "f")),
                    "material": (material or {}).get("basis", "材料未另註 · 資源表原報"),
                }


def _scoped_forecast_proofs(edition, document, project, survey, qualified, profile):
    temporal = display_temporal(qualified, edition)
    if not temporal or not linked_study_release(project, edition, document, temporal, profile):
        return ()
    if edition.get("display_disclosure_capture_sha256"):
        return tuple(TemporalEvidence(**value) for value in edition["temporal_evidence"])
    capture, sha = edition["receipt_sha256"], edition["sha256"]
    if edition.get("display_dated_capture_sha256") != capture:
        return ()
    return (verify_publisher_edition({"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH",
                                     "source_sha256": sha, "capture_sha256": capture},
                                     receipt=json.loads(survey.cas.read(capture)), edition=edition,
                                     timezone=survey.research_timezone, reference_sha=capture),)


def supplemental_forecasts(cases, editions, registry, survey, cutoff, *, qualified=None, study_profile=None):
    """Re-use the exact-source production bindings for newly verified disclosures."""
    from .forecast import review_bound_production_scenario

    by_case = {(pid, e["sha256"]): e for pid, sources in editions.items() for e in sources
               if e.get("display_disclosure_capture_sha256")}
    first_editions = {(pid, e["sha256"]): e for pid, sources in editions.items() for e in sources
                      if e.get("display_dated_capture_sha256")}
    for case in (*cases, *(study_profile or {}).get("forecast_bindings", ())):
        key = case["project_id"], case["source_sha256"]
        scoped = case.get("requires_scoped_study")
        edition = by_case.get(key) or (first_editions.get(key) if scoped else None)
        if not edition or not (document := survey.document(edition["sha256"])):
            continue
        try:
            proofs = (_scoped_forecast_proofs(edition, document, registry[key[0]], survey, qualified, study_profile)
                      if scoped else tuple(TemporalEvidence(**r) for r in edition["temporal_evidence"]))
            if not proofs:
                continue
            result = review_bound_production_scenario(document, edition, case, proofs, cutoff, registry[key[0]].name)
        except (DocumentError, OSError, ValueError):
            continue
        if result["status"] == "VERIFIED_SHADOW":
            for fact in forecast_display_rows(edition, case, result, proofs[0].public_on):
                yield key[0], fact


def display_issuer_title_references(project, editions, survey, qualified, state_names, reviewed):
    """Prefer existing title proofs and replay scoped issuer anchors for remaining gaps."""
    known = tuple(tenement_references(project, editions, survey, qualified, state_names=state_names))
    if known:
        yield from known
        return
    checked = [(edition, time) for edition in editions.values() if (time := display_temporal(qualified, edition))]
    for title, anchor, edition, time in reviewed_issuer_title_anchors(project, checked, survey, reviewed):
        yield title, source_anchor(edition, page=anchor.page, quote=anchor.quote, locator=anchor.locator,
                                   published_at=time.publication_date or "", role="ISSUER_REPORTED_TENEMENT",
                                   native_title=normalized_title_reference(title),
                                   earliest_proven_public_date=time.earliest_proven_public_date,
                                   temporal_decision_id=time.decision_id, rule="census-reviewed-issuer-title-v1")


def government_title_readback(inputs, projects, editions, survey, cutoff):
    """Reopen exact official title bytes and reuse the frozen registration verdict."""
    from .government_title_editions import title_identity
    from .public_source_intake import RECEIPT_SCHEMA

    pin = inputs.get("census_government_title_readback_v1")
    if not pin:
        return
    if pin["schema"] != "census-government-title-readback-v1":
        raise ValueError("Unknown historical title readback schema")
    spec, historical = (inputs[k] for k in ("government_title_editions_v1", "government_title_edition_receipt_v1"))
    if historical["research_cutoff"] > cutoff or historical["governed_binding_sha256"] != pin["frozen_binding_sha256"]:
        raise ValueError("Historical title verification is outside the display study")
    by_capture = {e["receipt_sha256"]: e for group in editions.values() for e in group}
    bindings = {(b["project_id"], b["jurisdiction"], title_identity(b["tenement_id"])): b for b in spec["bindings"]}
    try:
        intake = json.loads(survey.cas.read(pin["intake_sha256"]))
    except FileNotFoundError:
        return
    if intake["schema"] != RECEIPT_SCHEMA:
        raise ValueError("Historical title readback requires the original recapture receipt")
    for jurisdiction in pin["jurisdictions"]:
        source = spec["sources"][jurisdiction]
        matches = [row for row in intake["entries"] if row["status"] == "FETCHED"
                   and row["response"]["sha256"] == source["source_sha256"]]
        if len(matches) != 1:
            continue
        try:
            facts = tuple(_registered_title_facts(
                jurisdiction, source, matches[0], historical["records"], bindings, projects, by_capture, survey, pin,
            ))
        except FileNotFoundError:
            continue
        yield from facts


def _registered_title_facts(jurisdiction, source, capture, records, bindings, projects, editions, survey, pin):
    from .government_title_editions import NativeHolder, read_government_title_rows, title_identity, verify_native_title_scope
    from .public_intake_schedule import verify_intake_objects

    verify_intake_objects(survey.cas, capture)
    digest = source["source_sha256"]
    cases = [r for r in records if r["jurisdiction"] == jurisdiction and r["holders"]]
    native = read_government_title_rows(survey.cas.read(digest), jurisdiction, (r["tenement_id"] for r in cases))
    for record in cases:
        pid, ident = record["project_id"], title_identity(record["tenement_id"])
        binding = bindings[pid, jurisdiction, ident]
        try:
            scope = verify_native_title_scope(binding, projects[pid], editions, editions, survey.cas, survey.cache)
        except (DocumentError, OSError, ValueError):
            continue
        if not scope:
            continue
        for holder in record["holders"]:
            proof, temporal = holder["evidence"], holder["temporal_decision"]
            if (holder["status"] != "VERIFIED" or temporal["status"] != "ELIGIBLE"
                    or (proof["source_sha256"], proof["source_capture_sha256"], proof["source_url"])
                    != (digest, source["receipt_sha256"], capture["url"])):
                continue
            native_match = [raw for raw in native.get(ident, ()) if isinstance(raw, NativeHolder)
                            and (raw.party, raw.locator) == (holder["legal_name"], proof["locator"])]
            if len(native_match) != 1:
                continue
            yield pid, ident, {"sha256": digest, "url": proof["source_url"], "locator": proof["locator"],
                               "quote": proof["quote"], "metadata": {
                                   "scope": scope, "edition_date": proof["effective_on"],
                                   "frozen_verification_sha256": pin["frozen_verification_sha256"],
                                   "intake_sha256": pin["intake_sha256"], "temporal_decision_id": temporal["decision_id"],
                               }}


# Public entry points for evidence-bound Census readback.
FORECAST_DATE_WINDOW = _DATE_WINDOW
planned_start_tokens = _planned_start_tokens
