"""Bind controlled Census display attributes to a qualified registered edition."""

from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
import re
from subprocess import SubprocessError

from .deposit_classification import registered_deposit_description
from .development import STUDY_STAGES, review_development_language, study_results_released
from .geography import transform_site_to_wgs84
from .issuer_status import index_scope_aliases
from .observations import NUMBER
from .resource_table_binding import column_spans_overlap, layout_line_spans
from .researcher_resource_rules import COORDINATES, DESCRIPTIVE, TENEMENT

DESCRIPTIVE_FIELDS = frozenset({"deposit_type", "development_stage", "latest_study", "planned_start",
                               "forecast_annual_output", "product"})
FIELD_RULES = {**dict.fromkeys(DESCRIPTIVE_FIELDS, DESCRIPTIVE), "coordinates": COORDINATES, "tenements": TENEMENT}
_PRODUCTS = {
    "MREC": r"mixed rare earth carbonates?|MREC",
    "MREH": r"mixed rare earth hydroxides?|MREH",
    "MREO": r"mixed rare earth oxides?|MREO",
    "NDPR_OXIDE": r"NdPr oxide",
    "REE_CONCENTRATE": r"rare earth(?: element)? concentrate|REEC",
    "HMC": r"heavy mineral concentrate|HMC",
    "ZIRCON": r"zircon (?:flour|concentrate|product)",
    "TREO": r"total rare earth oxides?|TREO",
}
_PRODUCT = re.compile(r"\b(?:" + "|".join(f"(?P<{key}>{value})" for key, value in _PRODUCTS.items()) + r")\b", re.I)
_FORECAST = re.compile(rf"(?P<amount>{NUMBER})\s*(?P<unit>[kM]?tpa\b|(?:Mt|kt|t|tonnes)\s+(?:per annum|per year))", re.I)
_PRODUCTION = re.compile(r"\b(?:produc(?:e[ds]?|ing|tion)|output|saleable|final product|commercial product|forecast)\b", re.I)
_STUDY_RATE = re.compile(r"\b(?:average|steady[- ]state|nameplate|annual|per annum|per year)\b", re.I)
_PLANNED = re.compile(
    r"\b(?:first (?:commercial )?production|production commencement|(?:start|commencement) of (?:commercial )?production"
    r"|commissioning|construction)\b.{0,42}?\b(?:planned|targeted|scheduled|expected|projected)\b"
    r".{0,28}?\b(?P<year>20\d{2})\b", re.I,
)
_PLANNED_BEFORE = re.compile(
    r"\b(?:targeting|expecting|plans? for|aims? for)\s+(?:first (?:commercial )?production|commissioning|construction)"
    r".{0,24}?\b(?P<year>20\d{2})\b", re.I,
)
_NON_COMMERCIAL = re.compile(r"\b(?:pilot|bench|testwork|trial|demonstrat\w*|concept|first pass|sample shipments?|analogue|assay|drill\w*|oxide values)\b", re.I)
_EXPERIMENTAL_PRODUCT = re.compile(
    r"\b(?:testwork|metallurgical (?:bulk sample|program|composites|testing|test work)|bench|pilot|trial|acid bake|"
    r"bulk (?:[A-Z]{2,6} and )?[A-Z]{2,6} production|precipitation to produce.{0,40}\bkg|price forecasts?)\b", re.I,
)
_PENDING_STUDY = re.compile(r"\b(?:once|when|if|until|after)\s+(?:the |an? |its )?(?:(?:updated|new|final|revised|proposed) ){0,2}(?:PFS|DFS|BFS|Scoping Study|Pre[- ]?Feasibility Study|Definitive Feasibility Study)\b", re.I)
_REGIONAL_DEPOSIT = re.compile(r"\b(?:province[- ]scale|[Oo]rogen|largest REE deposit|district[- ]scale)\b")
_OTHER_SUBJECT = re.compile(r"\b(?:other projects?|nearby projects?|adjacent projects?|neighbouring|comparable projects?)\b", re.I)
_STUDY_BFS = re.compile(r"\b(?:bankable feasibility study|BFS)\b", re.I)
_BFS_RELEASE = re.compile(r"\b(?:published|released|announces? the results of)\s+(?:the |a )?(?:Bankable Feasibility Study|BFS)\b", re.I)
_REFERENCE = re.compile(r"\b(?:refer to|as a comparison|peer project|benchmark against|compared with)\b", re.I)
_SUBJECT = re.compile(r"\b(?P<name>[A-Z][\w&’'-]*(?:\s+[A-Z][\w&’'-]*){0,6})\s+(?i:project|deposit)\b")
_GEOGRAPHIC_OTHER = re.compile(r"\b(?:Qu[eé]bec|Canada|Canadian|North America|Montreal|Brazil|China|US|United States|"
                               r"Tanzania|Malawi|Greenland)\b", re.I)
_OTHER_PRODUCT = re.compile(r"\b(?:spodumene|lithium (?:hydroxide|carbonate|deposit|project|mineralisation)|gold concentrate)\b", re.I)
_STUDY_TERMS = {
    "MRE": r"(?:MRE|Mineral Resource Estimate)",
    "Scoping": r"(?:Scoping Study)",
    "PFS": r"(?:PFS|Pre[- ]?Feasibility Study|Preliminary Feasibility Study)",
    "DFS": r"(?:DFS|Definitive Feasibility Study)",
    "BFS": r"(?:BFS|Bankable Feasibility Study)",
}
_STUDY_PREDICATE = r"(?:completed|finalised|finalized|finished|published|released|issued)"
_COORD = re.compile(r"\b(?P<axis>easting|northing|latitude|longitude)\b\s*(?:\([^)]{1,20}\))?\s*[:=]?\s*"
                    rf"(?P<digits>[+-]?{NUMBER})(?:\s*°?\s*(?P<direction>[NSEW])\b)?", re.I)
_SIMPLE_E = re.compile(rf"(?<![\w.])(?P<digits>{NUMBER})\s*(?:m\s*)?E\b")
_SIMPLE_N = re.compile(rf"(?<![\w.])(?P<digits>{NUMBER})\s*(?:m\s*)?N\b")
_GRID = re.compile(r"\b(?:MGA|UTM)\s*(?:Zone|Z)\s*(5[0-6])\b", re.I)
_DATUM = re.compile(r"\b(?:GDA\s*(?:1994|94|2020)|WGS\s*84)\b", re.I)
_POSITION = re.compile(r"\b(?:project|mine|deposit|prospect)\s+(?:location|position|coordinates?|cent(?:er|re|roid))\b|"
                       r"\b(?:mine|project|deposit)\b.{0,45}\b(?:is located|is situated)\b", re.I)
_COLLAR = re.compile(r"\b(?:collars?|drillholes?|drill holes?)\b", re.I)
_AXIS = re.compile(r"\b(easting|northing|latitude|longitude)\b", re.I)
_AXIS_NUMBER = re.compile(rf"[+-]?{NUMBER}(?:\s*°?\s*[NSEW])?", re.I)
_TITLE = re.compile(r"(?<!\w)(?:EL|ELA|EPM|ML|MLA|MEL|RL|E|M)\s*\d{1,6}(?:\s*/\s*\d{1,6})?\b", re.I)
_SCHEDULE = re.compile(r"\b(?:tenement|mining (?:lease|title)|exploration licence)\s+(?:schedule|table|details|register)\b|"
                       r"\b(?:schedule|table)\s+of\s+(?:mining\s+)?tenements\b", re.I)
_TITLE_PROJECT_COLUMN = re.compile(r"\b(?:licen[cs]e|tenement|holder)\b.{0,150}\bproject\s+(?:status|area|licen[cs]e)", re.I)
_PROJECT_NAME_SUFFIX = re.compile(r"\b(?:rare earths?|mineral sands?|critical minerals?|ree|exploration)\b", re.I)
_REFERENCE_STUDY = re.compile(r"\b(?:in connection with|since|consistent with|evaluated through|used for)\s+(?:the |its |this )?(?:DFS|PFS|BFS)\b|"
                              r"\b(?:DFS|PFS|BFS)[ -]published\s+(?:Ore Reserves?|Mineral Resources?)\b", re.I)
_CITATION = re.compile(r"\b(?:sources?|references?)\s*:\s*\S", re.I)
_MINERAL_ASSOCIATION = re.compile(r"\b(?:is associated with|mineral association|mineral grains?|sample mount)\b", re.I)
_SCOPED_RATE_BULLET = re.compile(
    rf"^[•●▪–-]\s*(?P<product>REO|rare earth oxides?|NdPr oxide|MREC)\s*:\s*"
    rf"(?P<qualifier>approximately\s+|~\s*)?(?P<amount>{NUMBER})\s*(?P<unit>tpa|tonnes per annum)[.;]?$",
    re.I,
)
_FINANCE_REFERENCE = re.compile(r"\b(?:payability|price assumptions?|basket value|payable metal credits?)\b", re.I)
_DESIGN_OUTPUT_SECTION = re.compile(r"\bproduction rate\b.{0,140}\b(?:produc(?:ing|es)|output)\s*:", re.I)


_GEOLOGY_ROW = re.compile(r"^\s*(?:Geology|Deposit type|Mineralisation style)\s*(?:[:|]|\s{2,})\s*", re.I)
_STUDY_HEADING = re.compile(r"\b(Scoping Study|Pre[- ]?Feasibility Study|Preliminary Feasibility Study|"
                            r"Definitive Feasibility Study|Bankable Feasibility Study)\b", re.I)
_STUDY_NOT_RESULT = re.compile(r"\b(?:commissioned|commencement|planned|under way|underway|progress|update on|"
                               r"tender|start(?:ed|ing)?|engaged|scope of work)\b", re.I)
_STAGE_EXPLORATION = re.compile(r"\b(?:at (?:an? |the )?(?:early[- ]stage )?exploration stage|"
                                r"(?:remains?|is) (?:an? )?early[- ]stage exploration project|"
                                r"is currently in (?:the )?exploration phase)\b", re.I)
_SCHEDULE_YEAR = re.compile(r"^\s*(?:first (?:commercial )?production|construction start|"
                            r"(?:plant )?commissioning|first ore)\s*(?:[:|–-]|\s{2,})\s*(?P<year>20\d{2})\b", re.I)


def _report_heading(quote, context):
    if len(quote.split()) > 21 or _STUDY_NOT_RESULT.search(quote):
        return None
    matches = list(_STUDY_HEADING.finditer(quote))
    if len(matches) != 1:
        return None
    # Scoping Study alone can designate work in progress. A title announcing
    # results or a cover for the actual PFS/DFS/BFS identifies the deliverable.
    if not re.search(r"\b(?:results|completed|delivers|outcomes|report)\b", quote, re.I):
        if _STUDY_NOT_RESULT.search(context[:480]) or matches[0][0].casefold() == "scoping study":
            return None
    for stage, term in _STUDY_TERMS.items():
        if re.fullmatch(term, matches[0][0], re.I):
            return {"code": stage, "value": stage, "claim_role": "COMPLETED", "binding_basis": "SOURCE_REPORT_TITLE"}
    return None


def _structured_description(field, quote, context, is_title):
    if field in {"development_stage", "latest_study"} and is_title:
        return _report_heading(quote, context)
    if field == "planned_start" and (match := _SCHEDULE_YEAR.search(quote)):
        return {"value": match["year"], "claim_role": "ENGINEERING_PLAN", "binding_basis": "PUBLISHED_SCHEDULE"}
    if field == "deposit_type" and _GEOLOGY_ROW.search(quote):
        return descriptive_value(field, _GEOLOGY_ROW.sub("", quote))
    return None


def descriptive_value(field, quote):
    """Use source assertions and existing domain roles rather than extracted keywords."""
    if field == "deposit_type":
        if _MINERAL_ASSOCIATION.search(quote):
            return None
        result = registered_deposit_description(quote)
        return {"code": result[0], "value": result[1]} if result else None
    if field in {"development_stage", "latest_study"}:
        if field == "development_stage" and _STAGE_EXPLORATION.search(quote):
            return {"code": "A", "value": "探勘", "claim_role": "EXPLORATION_STAGE"}
        if _PENDING_STUDY.search(quote) or _REFERENCE_STUDY.search(quote) or _CITATION.search(quote):
            return None
        milestones = [(stage, status) for stage, status, _ in review_development_language(quote)
                      if status in {"ATTAINED", "COMPLETED"}]
        if _STUDY_BFS.search(quote) and _BFS_RELEASE.search(quote):
            milestones.append(("BFS", "COMPLETED"))
        if len(milestones) != 1:
            return None
        stage, role = milestones[0]
        if stage in _STUDY_TERMS and not _study_confirmed(stage, quote):
            return None
        if field == "latest_study":
            if stage not in STUDY_STAGES | {"BFS"} or not (
                    _BFS_RELEASE.search(quote) if stage == "BFS" else study_results_released(stage, quote)):
                return None
        return {"code": stage, "value": stage, "claim_role": role}
    if _NON_COMMERCIAL.search(quote):
        return None
    if field == "planned_start":
        match = _PLANNED.search(quote) or _PLANNED_BEFORE.search(quote)
        return {"value": match["year"], "claim_role": "ENGINEERING_PLAN"} if match else None
    return _product_value(field, quote)


def _study_confirmed(stage, quote):
    term = _STUDY_TERMS[stage]
    scans = (
        rf"\b{_STUDY_PREDICATE}\s+(?:an? |the |its )?(?:comprehensive |updated |new |initial )?{term}\b",
        rf"\b{term}\s+(?:(?:has|had|was|been|is)\s+){{0,3}}{_STUDY_PREDICATE}\b",
    )
    return any(re.search(p, quote, re.I) for p in scans) or (stage in STUDY_STAGES and study_results_released(stage, quote))


def _product_value(field, quote):
    if _FINANCE_REFERENCE.search(quote) and not re.search(r"\b(?:produc(?:e|es|ing)|will be produced|annual output)\b", quote, re.I):
        return None
    products = {match.lastgroup: match[0] for match in _PRODUCT.finditer(quote)}
    if len(products) != 1 or not _PRODUCTION.search(quote):
        return None
    code, literal = next(iter(products.items()))
    if field == "product":
        if re.search(r"(?:\b(?:or|and/or)\s+|/)\s*(?:hydroxide|carbonate|oxide|concentrate)\b", quote, re.I):
            return None
        return {"value": literal, "basis": code, "claim_role": "PRODUCT_REPORTED"}
    rates = list(_FORECAST.finditer(quote))
    if field == "forecast_annual_output" and len(rates) == 1 and _STUDY_RATE.search(quote):
        amount, unit = rates[0]["amount"], rates[0]["unit"]
        if Decimal(amount.replace(",", "")) > 0:
            return {"value": amount, "raw_value": amount, "raw_unit": unit,
                    "unit": unit, "basis": code, "claim_role": "FORECAST"}
    return None


def _documented_design_output(quote, context, cover, project):
    """Read a labelled product quantity in an issuer-prepared scoping report table."""
    literal = _SCOPED_RATE_BULLET.fullmatch(quote)
    if not literal or not _DESIGN_OUTPUT_SECTION.search(context) or not _named(cover, project):
        return None
    if not re.search(r"\b(?:scoping report|environmental impact statement)\b", cover, re.I):
        return None
    raw = literal["amount"]
    if Decimal(raw.replace(",", "")) <= 0:
        return None
    basis = literal["product"]
    return {"value": (literal["qualifier"] or "") + raw, "raw_value": raw, "raw_unit": literal["unit"],
            "unit": "tpa", "basis": basis, "claim_role": "FORECAST", "context": {
                "period": "REPORTED_PROJECT_DESIGN_RATE", "production_table_header": _DESIGN_OUTPUT_SECTION.search(context).group(),
                "reported_product": basis, "literal_scenario": "Scoping design",
            }}


_ANGULAR = re.compile(r"(?<![\d.])(-\d{2}\.\d+)\s*°?\s*[,;/ ]\s*(1\d\d\.\d+)\s*°?(?![\d.])")
_DMS_PART = r"(\d{2,3})\s*°\s*(\d{1,2})\s*[′']\s*(\d{1,2}(?:\.\d+)?)\s*[″\"]"
_DMS = re.compile(_DMS_PART + r"\s*S\s*[,;/ ]\s*" + _DMS_PART + r"\s*E\b", re.I)
_DRILL_HEADER = re.compile(r"\b(?:azimuth|dip|depth|hole\s*id)\b", re.I)


def _angular_pair(quote):
    pairs = [(Decimal(a), Decimal(b)) for a,b in _ANGULAR.findall(quote)]
    for tokens in _DMS.findall(quote):
        d,m,s,x,y,z = map(Decimal,tokens)
        if max(m,s,y,z)<60:
            pairs.append((-(d+m/60+s/3600), x+y/60+z/3600))
    return pairs[0] if len(pairs)==1 else None


def _coordinates_in_text(quote):
    coordinates = defaultdict(list)
    for match in _COORD.finditer(quote):
        axis = match["axis"].lower()
        value = Decimal(match["digits"].replace(",", ""))
        hemisphere = (match["direction"] or "").upper()
        if (axis == "latitude" and hemisphere in {"E", "W"}) or (axis == "longitude" and hemisphere in {"N", "S"}):
            continue
        if hemisphere in {"S", "W"}:
            value = -abs(value)
        elif hemisphere in {"N", "E"}:
            value = abs(value)
        coordinates[axis].append(value)
    if not coordinates:
        for axis, pattern in (("easting", _SIMPLE_E), ("northing", _SIMPLE_N)):
            coordinates[axis].extend(Decimal(x["digits"].replace(",", "")) for x in pattern.finditer(quote))
    return coordinates


def _pair_in_bounds(lat, lon):
    return -45 <= lat <= -9 and 110 <= lon <= 155


def reported_coordinate_pair(quote):
    """Validate a printed position pair, preserving the datum and conversion method."""
    if _COLLAR.search(quote) and not _POSITION.search(quote):
        return None
    if _DRILL_HEADER.search(quote):
        return None
    values = _coordinates_in_text(quote)
    if not any(values.values()) and (pair := _angular_pair(quote)):
        values["latitude"].append(pair[0])
        values["longitude"].append(pair[1])
    datum = _DATUM.search(quote)
    crs_text = re.sub(r"\s+", "", datum[0]).upper() if datum else ""
    if len(values.get("latitude", ())) == len(values.get("longitude", ())) == 1:
        latitude, longitude = values["latitude"][0], values["longitude"][0]
        if not _pair_in_bounds(latitude, longitude):
            return None
        coords = [str(latitude), str(longitude)]
        return {"coordinates": coords, "value": ", ".join(coords), "datum": datum[0] if datum else "NOT_STATED",
                "transformation": "AS_REPORTED_ANGULAR_PAIR", "native_coordinates": coords}
    if len(values.get("easting", ())) != 1 or len(values.get("northing", ())) != 1 or not (grid := _GRID.search(quote)):
        return None
    zone = grid[1]
    prefix = {"GDA94": "283", "GDA1994": "283", "GDA2020": "78", "WGS84": "327"}.get(crs_text)
    if not prefix:
        return None
    source_crs = f"EPSG:{prefix}{zone}"
    easting, northing = values["easting"][0], values["northing"][0]
    if not (100_000 <= easting <= 900_000 and 5_100_000 <= northing <= 9_100_000):
        return None
    try:
        longitude, latitude = transform_site_to_wgs84(str(easting), str(northing), source_crs)
    except (OSError, SubprocessError, ValueError):
        return None
    if not _pair_in_bounds(latitude, longitude):
        return None
    coords = [format(value.quantize(Decimal("0.00001")), "f") for value in (latitude, longitude)]
    return {"coordinates": coords, "value": ", ".join(coords), "datum": datum[0], "native_crs": source_crs,
            "transformation": "GDAL_EPSG_4326", "native_coordinates": [str(easting), str(northing)]}


def coordinate_table_pair(lines, project):
    """Bind a printed project/site row to both columns of its own header."""
    pairs = {}
    for index, header in enumerate(lines):
        axes = list(_AXIS.finditer(header))
        names = {axis[0].lower() for axis in axes}
        if len(axes) != 2 or names not in ({"easting", "northing"}, {"latitude", "longitude"}):
            continue
        caption = " ".join(lines[max(0, index - 2):index + 1])
        if _DRILL_HEADER.search(caption):
            continue
        for raw in lines[index + 1:index + 4]:
            row = raw.strip()
            if not row:
                continue
            if _AXIS.search(row):
                break
            if not _named(row, project) or _COLLAR.search(row + " " + caption):
                continue
            cells = re.split(r"\s{2,}|\t+|\s*\|\s*", row)
            if len(cells) != 3 or not all(_AXIS_NUMBER.fullmatch(value) for value in cells[-2:]):
                continue
            literal = " ".join(f"{axis[0]} {value}" for axis, value in zip(axes, cells[-2:]))
            pair = reported_coordinate_pair(f"Project coordinates {literal} {caption}")
            if pair:
                pairs[tuple(pair["coordinates"])] = {**pair, "table_header": header.strip(), "table_row": row,
                                                     "geometry_role": "PROJECT_OR_DEPOSIT_POINT"}
    return next(iter(pairs.values())) if len(pairs) == 1 else None


def _named(text, project):
    return any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I) for name in _project_names(project))


def _project_names(project):
    aliases = index_scope_aliases(project)
    parent = re.split(r"\s+[—–]\s+", project.name, maxsplit=1)[0]
    parent = re.split(r"\s+(?:development study|resource estimate study) within\s+", parent, maxsplit=1, flags=re.I)[0]
    short = _PROJECT_NAME_SUFFIX.split(parent, maxsplit=1)[0].removesuffix(" Project").strip(" -–—")
    if len(short) >= 4:
        aliases = (*aliases, short)
    return tuple(sorted(set(aliases), key=lambda name: (-len(name), name)))


@lru_cache(maxsize=8)
def _project_mentions(projects):
    names = defaultdict(set)
    for project in projects:
        for name in _project_names(project):
            names[name.casefold()].add(project.project_id)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(name) for name in sorted(
        names, key=lambda name: (-len(name), name))) + r")(?!\w)", re.I)
    return pattern, dict(names)


def registered_subject_conflict(quote, preceding, cover, project, registry, *, further_text=()):
    """Look for affirmative attribution to another project within the source context."""
    if not registry:
        return False
    pattern, projects = _project_mentions(tuple(registry.values()))
    for text in (quote, preceding, cover, *further_text):
        matches = [projects[hit[0].casefold()] for hit in pattern.finditer(text)]
        if matches:
            return project.project_id not in matches[-1]
    return False


def reported_tenement_numbers(text):
    """Return literal identifiers recognized by the registered mining-title parser."""
    codes = {re.sub(r"\s+", "", match[0]).upper() for match in _TITLE.finditer(text)}
    return sorted(code for code in codes if not re.fullmatch(r"[EM]\d+", code))


def _project_title_alias(project, registry, cover):
    """Allow an omitted commodity only when the registered name also appears on the cover."""
    if cover is not None and not _named(cover, project):
        return ""
    alias = re.split(r"\s+(?:kaolin|rare earths?|ree|heavy mineral|critical mineral|niobium|lithium|li)\b",
                     project.name, maxsplit=1, flags=re.I)[0]
    if alias == project.name or len(alias) < 5:
        return ""
    match = re.compile(rf"^{re.escape(alias)}\b", re.I)
    ids = {p.project_id for p in registry.values() if any(match.search(n) for n in _project_names(p))}
    return alias if ids == {project.project_id} else ""


def _title_schedule(alias, pages):
    """Use only titles printed in the exact project lane, never interpolate a reported range."""
    for page, body in enumerate(pages, 1):
        header = ()
        for number, line in enumerate(body.splitlines(), 1):
            spans = layout_line_spans(line, page, number, disjoint=True)
            if [span.text.upper() for span in spans[:2]] == ["TENEMENT", "PROJECT"]:
                header = spans[:2]
                continue
            if len(spans) < 2 or not _TITLE.fullmatch(spans[0].text):
                header = ()
                continue
            if (header and spans[1].text.casefold() == alias.casefold()
                    and all(column_spans_overlap(a, b) for a, b in zip(header, spans[:2], strict=True))):
                yield page, number, " ".join(line.split()), spans[0].text, header[0].line


def _declared_titles(project, registry, pages):
    alias = _project_title_alias(project, registry, None)
    if not alias:
        return
    literal = re.escape(project.name).replace("–", "[-–/]")
    declaration = re.compile(rf"\b{literal} consists of (\d+) tenements?\s*,?\s*\(([^)]+)\)", re.I)
    facts = [(page, " ".join(line.split()), hit) for page, body in enumerate(pages, 1)
             for line in body.splitlines() if (hit := declaration.search(line))]
    if len(facts) != 1:
        return
    source, statement, match = facts[0]
    rows = list(_title_schedule(alias, pages))
    code_set = {row[3] for row in rows}
    endpoints = set(reported_tenement_numbers(match[2]))
    if not endpoints or len(code_set) != int(match[1]) or not endpoints <= code_set:
        return
    applications = all(re.search(r"\bApplication\b", row[2], re.I) for row in rows)
    for page, number, quote, code, header in rows:
        yield page, number, quote, dict(value=code, tenement_codes=[code], binding_basis="REGISTERED_PROJECT_TITLE_SCHEDULE",
                                       title_confirmation=dict(page=source, quote=statement), title_header_line=header,
                                       title_subject=alias, basis="申請中 · 非已授予礦權" if applications else "原報識別碼 · 未判定現況")


def corroborated_title_statements(project, registry, edition, pages):
    """Resolve short prospect references only with a second original title witness."""
    if not pages or project.project_id not in edition["project_ids"]:
        return
    yield from _declared_titles(project, registry, pages)
    if tuple(edition["project_ids"]) != (project.project_id,):
        return
    cover = " ".join(pages[0].split())
    alias = _project_title_alias(project, registry, cover)
    if not alias:
        return
    pattern = re.compile(rf"^(?:the )?{re.escape(alias)} (?:prospect|project|deposit) is (?:located )?within "
                         r"(?:tenement |licen[cs]e )?", re.I)
    assertions, witnesses = [], []
    for page, native in enumerate(pages, 1):
        for line, raw in enumerate(native.splitlines(), 1):
            quote = " ".join(raw.split())
            codes = reported_tenement_numbers(quote)
            if len(codes) != 1 or _OTHER_SUBJECT.search(quote) or _REFERENCE.search(quote):
                continue
            if registered_subject_conflict(quote, "", "", project, registry):
                continue
            if (m := pattern.match(quote)) and _TITLE.match(quote, m.end()):
                assertions.append((page, line, quote, codes[0]))
            elif re.search(r"\b(?:all work being reported is from|results are reported from solely within)\b", quote, re.I):
                witnesses.append((page, line, quote, codes[0]))
    if len({x[-1] for x in assertions + witnesses}) != 1:
        return
    for page, line, quote, code in assertions:
        other = next((w for w in witnesses if w[0] != page), None)
        if other:
            yield page, line, quote, dict(value=code, tenement_codes=[code], binding_basis="PROJECT_NAMED_SENTENCE",
                                        title_confirmation=dict(page=other[0], line=other[1], quote=other[2]),
                                        title_subject=alias)


def _title_value(quote, context, project, edition):
    if "\\" in quote or ".mxd" in quote.casefold():
        return None
    named = _named(quote, project)
    if _TITLE_PROJECT_COLUMN.search(context) and not named:
        return None
    schedule = _SCHEDULE.search(context) and (_named(context, project) or len(edition["project_ids"]) == 1)
    if not (named or schedule):
        return None
    codes = reported_tenement_numbers(quote)
    if not codes:
        return None
    return {"value": " · ".join(codes), "tenement_codes": codes, "binding_basis": (
        "PROJECT_NAMED_SENTENCE" if named else "REGISTERED_PROJECT_TITLE_SCHEDULE"
    )}


def _other_subject(quote, context, project):
    if _OTHER_SUBJECT.search(quote) or _REFERENCE.search(quote):
        return True
    if _GEOGRAPHIC_OTHER.search(context or quote) and not _named(quote, project):
        return True
    return any(not re.fullmatch(r"(?:The|This|Company|Our|such|the)(?:\s+(?:REE|Rare|Earth|Critical|Minerals?))*", hit["name"])
               and not _named(hit["name"], project) for hit in _SUBJECT.finditer(quote))


def local_project_context(quote, context, cover, project, edition):
    """Use a project-focused registered edition, or an independently named local section."""
    if _other_subject(quote, context, project):
        return False
    directly = _named(quote, project)
    named_section = _named(context, project)
    if len(edition["project_ids"]) > 1:
        return directly
    # For a single registrant, the source title can establish attribution even
    # when the quote and its local section do not repeat the project name.
    named_cover = _named(cover, project)
    other_cover = any(not _named(hit["name"], project)
                      for hit in _SUBJECT.finditer(cover[:650]) if len(hit["name"]) > 5)
    return directly or named_section or (named_cover and not other_cover)


def study_scope_conflict(quote,context,project):
    """Registration may establish a subject, but never override an explicitly different operation."""
    text=" ".join(context.split())
    local=" ".join(quote.split())
    if _PENDING_STUDY.search(local):
        return "FIELD_BINDING_UNBOUND"
    commodity=r"\b(?:bauxite|coal|iron ore|gold|lithium|uranium|copper|nickel)\b"
    rare=r"\b(?:REEs?|TREO|rare earths?|NdPr)\b"
    if re.search(commodity,local,re.I) and not (_named(local,project) or re.search(rare,local,re.I)):
        return "PROJECT_SCOPE_UNBOUND"
    if local and local in text:
        section=text.split(local,1)[0][-200:]
        if re.search(commodity+r"[^.]{0,48}\b(?:project|mine|operations?|deposit)\b",section,re.I):
            if not _named(section+" "+local,project) and not re.search(rare,section,re.I):
                return "PROJECT_SCOPE_UNBOUND"
    return ""


def resolve_binding(field, quote, context, project, edition, publication, *, cover="", lines=(), preceding="", registry=None, is_title=False):
    """Resolve a held display lead only under its registered field purpose."""
    if not publication:
        return None, "PUBLICATION_DATE_UNBOUND"
    if project.project_id not in edition["project_ids"] or _other_subject(quote, quote, project):
        return None, "PROJECT_SCOPE_UNBOUND"
    # A heading shared by a corporate report does not require an inline name.
    # The adjacent paragraph can still explicitly attribute it to another project.
    if field in {"development_stage","latest_study"} and (issue:=study_scope_conflict(quote,context,project)):
        return None,issue
    local = context if field in DESCRIPTIVE_FIELDS else preceding
    if (registered_subject_conflict(quote, preceding, local, project, registry, further_text=(cover,))
            or (preceding and _GEOGRAPHIC_OTHER.search(preceding) and not _named(quote, project))):
        return None, "PROJECT_SCOPE_UNBOUND"
    if field == "coordinates":
        candidate = coordinate_table_pair(lines, project)
        if not candidate and _POSITION.search(quote) and local_project_context(quote, context, cover, project, edition):
            candidate = reported_coordinate_pair(quote)
        if not candidate:
            return None, "LOCATION_UNBOUND"
    elif field == "tenements":
        candidate = _title_value(quote, context, project, edition)
    else:
        if field in {"planned_start", "forecast_annual_output", "product"} and _OTHER_PRODUCT.search(context) and not _named(quote, project):
            return None, "PROJECT_SCOPE_UNBOUND"
        if ((field in {"forecast_annual_output", "product"} and _EXPERIMENTAL_PRODUCT.search(context))
                or (field == "deposit_type" and (_REGIONAL_DEPOSIT.search(quote) or
                    ("spatially associated" in quote.casefold() and not _named(quote, project))))):
            return None, "FIELD_BINDING_UNBOUND"
        candidate = descriptive_value(field, quote) or _structured_description(field, quote, context, is_title)
        if candidate is None and field == "forecast_annual_output":
            candidate = _documented_design_output(quote, context, cover, project)
    if candidate is None:
        return None, "FIELD_BINDING_UNBOUND"
    return {**candidate, "binding_basis": candidate.get("binding_basis", "SOURCE_REGISTERED_TO_PROJECT")}, ""


def newest_binding(candidates):
    """Choose one literal value from the latest eligible publication and hold ties."""
    if not candidates:
        return None, ""
    def clock(record):
        return record.get("published_at") or record.get("published_at_upper_bound") or ""

    day = max(map(clock, candidates))
    same_day = [item for item in candidates if clock(item) == day]
    if len({item["value"] for item in same_day}) > 1:
        return None, "VALUE_CONFLICT"
    return min(same_day, key=lambda item: (item["sha256"], item["page"], item["locator"])), ""


def _project_title_rows(items, project):
    """When a schedule identifies the project per row, adjacent rows cannot inherit its name."""
    if project and any(_named(item["quote"], project) for item in items):
        return [item for item in items if _named(item["quote"], project)]
    return items


def latest_title_list(rows, project=None):
    """Choose a single dated title schedule, retaining every original spelling and status."""
    ranked = defaultdict(list)
    for row in rows:
        if row.get("rule_id")!=TENEMENT or not row.get("clause") or row.get("blocking_reason"):
            continue
        day = row.get("published_at") or row.get("published_at_upper_bound")
        if day:
            ranked[day,row["sha256"]].append(row)
    if not ranked:
        return None
    day = max(date for date,_ in ranked)
    versions = {}
    for (date,sha),items in sorted(ranked.items()):
        if date!=day:
            continue
        codes = defaultdict(list)
        for item in _project_title_rows(items, project):
            quote = item["quote"]
            if re.search(r"\b(?:surrender report|annual technical report|logging from|references:?)\b",quote,re.I):
                continue
            numbers = reported_tenement_numbers(item["candidate_value"])
            if len(numbers)>1 and re.search(r"\bwhere\b.*\bwhere\b",quote,re.I):
                continue
            for code in numbers:
                codes[code].append({k:item[k] for k in ("page","locator","quote")})
        if not codes:
            return None
        for witnesses in codes.values():
            labels = " ".join(w["quote"] for w in witnesses)
            if re.search(r"\b(dead|surrendered)\b",labels,re.I) and re.search(r"\b(live|current|granted)\b",labels,re.I):
                return None
        witness = min((i for i in items if any(i["quote"]==w["quote"] for a in codes.values() for w in a)),
                      key=lambda i:(i["page"],i["locator"]))
        versions[tuple(sorted(codes))] = (witness,dict(codes))
    if len(versions)!=1:
        return None
    identifiers,(source,proof) = next(iter(versions.items()))
    value = " · ".join(identifiers)
    return {**source, "candidate_value":value, "clause":{**source["clause"],"value":value,
            "tenement_codes":list(identifiers),"title_witnesses":proof,"binding_basis":"LATEST_PROJECT_TITLE_SCHEDULE"}}


def coordinate_leads(page, project):
    """Inspect numeric pairs even without axis keywords, never accept collar grids."""
    lines = page.splitlines()
    crs = sorted({m[0] for m in _DATUM.finditer(page)})
    zones = sorted({m[0] for m in _GRID.finditer(page)})
    frame = " ".join(crs+zones) if len(crs)==len(zones)==1 else ""
    for i,line in enumerate(lines):
        if not re.search(r"\d{2}°|\d{2}\.\d{2}|\d{6}",line):
            continue
        window = lines[max(0,i-3):i+2]
        context = " ".join(" ".join(window).split())
        if _DRILL_HEADER.search(context) or _COLLAR.search(context):
            continue
        pair = reported_coordinate_pair(line+" "+frame)
        if not pair and (match:=re.search(r"(?<!\d)(\d{6})[, /\t]+(\d{7})(?!\d)",line)):
            if re.search(r"easting.+northing",context,re.I):
                pair = reported_coordinate_pair(f"Easting {match[1]} Northing {match[2]} {frame}")
        if pair:
            accepted = _named(context,project) and (_POSITION.search(context) or _named(line,project))
            yield i+1, line.strip(), context, pair, bool(accepted)


def named_schedule_rows(lines, page, name, others):
    """Accept only explicit project/title pairs under one aligned heading."""
    heading = None
    matches = []
    for n, line in enumerate(lines, 1):
        spans = layout_line_spans(line, page, n, disjoint=True)
        if not spans:
            continue
        labels = [s.text.casefold() for s in spans]
        if set(labels[:2]) == {"project", "tenement"} and "status" in labels:
            if matches:
                return []
            heading = (n, spans, labels)
            continue
        if not heading:
            continue
        header_line, headers, columns = heading
        a, b = columns.index("project"), columns.index("tenement")
        if len(spans) < 2 or not name.fullmatch(spans[a].text):
            if matches:
                if b == 1 and reported_tenement_numbers(spans[0].text):
                    return []
                heading = None
            continue
        if any(other.fullmatch(spans[a].text) for other in others):
            return []
        status = headers[columns.index("status")]
        state = [span.text for span in spans if column_spans_overlap(status, span)]
        if len(state) != 1 or state[0].casefold() not in {"active", "granted", "pending", "application"}:
            return []
        code = reported_tenement_numbers(spans[b].text)
        if (len(code) != 1 or code[0] != re.sub(r"\s+", "", spans[b].text.upper())
                or not all(column_spans_overlap(headers[j], spans[j]) for j in (a, b))
                or re.search(r"\b(?:former|expired|surrendered|not active)\b", line, re.I)):
            return []
        matches.append((n, code[0], header_line))
    return matches


def prospect_caption(project, cover):
    """Issuer-prefixed registry name with two commodities in either printed order."""
    if not project.developer or not project.listing_code:
        return
    issuer = project.developer.split()[0]
    if len(issuer) < 4 or project.developer.casefold() not in cover.casefold():
        return
    if not re.search(rf"\bASX\s*:\s*{re.escape(project.listing_code)}\b", cover, re.I):
        return
    match = re.fullmatch(rf"{re.escape(issuer)} (.+?) (\w+)[–/-](\w+) Project", project.name, re.I)
    if not match:
        return
    location, a, b = map(re.escape, match.groups())
    products = rf"(?:{a}[–/-]{b}|{b}[–/-]{a})"
    anchors = re.findall(rf"\bTable \d+[.:] {location} {products} Prospect summary\b", cover, re.I)
    if len(anchors) == 1:
        return match[1], anchors[0]


def confirmed_prospect_host(project, cover, body):
    """Join a confirmed discovery to repeated, same-prospect wording on the same page."""
    origin = prospect_caption(project, cover)
    if not origin:
        return
    location, caption = origin
    issuer = re.escape(project.developer.split()[0])
    discovery = re.compile(
        rf"\b{issuer} has (?:identified|confirmed|discovered) (?:significant )?"
        r"(?:rare earth element|REE) minerali[sz]ation in (?:the )?clay[- ]rich,? weathering profile "
        rf"at (?:the )?(?P<child>[A-Za-z][\w -]{{1,40}}) Prospect (?:on|in) (?:the )?{re.escape(location)}\b",
        re.I,
    )
    for first in discovery.finditer(body):
        child = first['child']
        _, header, table = cover.split(caption)[0].rpartition("Prospect ")
        if not header or len(table) > 1600:
            continue
        if not re.search(rf"\b{re.escape(child)}\b", table):
            continue
        second = re.search(
            rf"\b{issuer} (?:completed [\d,]+ (?:drill )?holes|reported drilling results) at (?:the )?{re.escape(child)} Prospect "
            r"[^.;]{0,110}\bclay[- ]hosted (?:REE|rare earth element) minerali[sz]ation\.",
            body[first.end():first.end()+680], re.I)
        if not second:
            continue
        quote = body[first.start():first.end()+second.end()]
        if len(re.findall(r"\bProspect\b", quote, re.I)) != 2 or re.search(
                r"\b(?:no|not|regional|adjacent|elsewhere|potential|targeted|proposed|other|unconfirmed)\b",
                quote, re.I):
            continue
        meaning = descriptive_value("deposit_type", quote)
        if meaning and meaning["code"] == "iac":
            yield quote, child + " Prospect", meaning, table + caption
