"""Verify native study production scenarios as isolated Census shadow observations."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from .contracts import RawObservation, canonical_json
from .contracts.temporal import evaluate_temporal
from .development import bind_native_quote, publication_calendar_date
from .documents import DocumentCache, DocumentError
from .normalization import reported_interval
from .observations import NUMBER
from .registry import load_profile, load_registry
from .sources import ContentStore, IntegrityError, SCHEMA as SOURCE_SCHEMA, validate_edition_proofs


if TYPE_CHECKING:
    from .census_display import DisplayFact


SCHEMA = "source-bound-production-forecasts-v1"
NDPR_ONLY_NOTE = "NDPR_OXIDE_ONLY_FORECAST"
NDPR_ONLY_NOTE_SCHEMA = "ndpr-oxide-only-annual-forecast-note-v1"
_CONTEXT_ORACLE_SHA256 = "3db34d7949618bf2a27fde25fbd5d17d17fb2952c82fc7a3d27dc519c1bde3c9"
_CONTEXT_ORACLE_V2_SHA256 = "d2af32c8cc08509e7d8eeb58306c8427c65b38b611eb0a87c34b58715644a871"
_CONTEXT_ORACLE_V3_SHA256 = "338c54fa3b8b92f7c8fe722c1ebce081a1397dd715c54a28ddda79d4e18bdc4c"
_CONTEXT_ORACLE_V4_SHA256 = "44ae15cc401409c1dd3cf0f5d7d3316345e2f19840a11fbe8780270d32a949d1"
_ANNUAL_NDPR_TARGET = rf"\bAverage {NUMBER} tpa NdPr production during years [0-9]+-[0-9]+"
_PRODUCT_AVERAGE_NOTE = (
    "Average production is calculated as the arithmetic annual average following the anticipated two year ramp up "
    "period and excluding the final years of production from low grade stockpiles"
)
_PRODUCT_TABLE_NDPR = rf"Average REO\* Product \(%\) \(%\) \(t\) NdPr Oxide >?{NUMBER}% >?{NUMBER}% "
_PRODUCT_TABLE_SEG_HRE = rf"SEG/HRE Oxide >?{NUMBER}% >?{NUMBER}% {NUMBER}"
_PRODUCT_TABLE_PERIOD = rf" \* {re.escape(_PRODUCT_AVERAGE_NOTE)}\."
_REMC_RATE_TABLE = (r"Table \d+: Recoveries and saleable production assumed in the Study\. "
                    r"Recovery to Average annual Product LOM saleable \(kt\) Testwork basis product \(%\) \(ktpa\) ")
_REMC_RATE_PERIOD = r".{0,1200}?Average annual figures are over approximately \d+ years of full production\."
_STUDY_ANNUAL_PRODUCT_ROWS = {
    "DY_OXIDE": ("Dysprosium oxide", "Dysprosium oxide", "DY_OXIDE_AS_REPORTED"),
    "Y_OXIDE": ("Yttrium oxide", "Yttrium oxide", "Y_OXIDE_AS_REPORTED"),
    "MIXED_REO": ("a mixed rare earths oxide", "Mixed rare earth oxide, as reported", None),
}
_STUDY_ANNUAL_ROWS_HEADING = (
    rf"\bAt (?P<ore_throughput>{NUMBER})\s*Mtpa, annual production from the "
    r"[\w .’'-]+ Project is expected to be:"
)
_STUDY_ANNUAL_ROWS = rf"(?: • {NUMBER} tonnes of [A-Za-z ]+?(?= •|$)){{0,8}}"


@dataclass(frozen=True, slots=True)
class StudyScenario:
    role: str
    quantity: str
    product: str
    unit: str
    material: str
    chemistry: str | None
    pattern: re.Pattern


_SCENARIOS = {
    "BASE_CASE_LIFE_OF_MINE_AVERAGE": StudyScenario(
        "FORECAST", "annual_contained_treo_in_mrec", "CONTAINED_TREO_IN_MREC", "tonnes per annum", "MREC", "TREO",
        re.compile(
            rf"\bBase Case financial model assum(?:es|ing) a life-of-mine average of "
            rf"(?P<qualifier>approximately )?(?P<token>{NUMBER}) tonnes per annum of contained TREO in MREC\b",
            re.I,
        ),
    ),
    "NOMINAL_PROCESSING_CAPACITY": StudyScenario(
        "ENGINEERING_PLAN", "annual_contained_treo_in_mrec", "CONTAINED_TREO_IN_MREC", "tonnes per annum", "MREC", "TREO",
        re.compile(
            rf"\bprocess design basis provides for production of MREC containing "
            rf"(?P<qualifier>approximately )?(?P<token>{NUMBER}) tonnes per annum of TREO at nominal processing capacity\b",
            re.I,
        ),
    ),
    "BASE_CASE_WET_FLOTATION_CONCENTRATE": StudyScenario(
        "FORECAST", "annual_wet_flotation_concentrate", "WET_FLOTATION_CONCENTRATE", "wet tonnes per annum",
        "FLOTATION_CONCENTRATE", None,
        re.compile(
            rf"\bselected base case treats {NUMBER} Mtpa of ROM ore and produces "
            rf"(?P<qualifier>approximately )?(?P<token>{NUMBER}) wet tonnes per annum of "
            rf"heavy rare earth enriched flotation concentrate\b",
            re.I,
        ),
    ),
    "REPORTED_ANNUAL_HMC_LIMIT": StudyScenario(
        "ENGINEERING_PLAN", "annual_heavy_mineral_concentrate_limit", "HEAVY_MINERAL_CONCENTRATE",
        "tonnes per year", "HEAVY_MINERAL_CONCENTRATE", None,
        re.compile(rf"\bOnce operational, the project will produce (?P<qualifier>up to )(?P<token>{NUMBER}) "
                   rf"tonnes per year of heavy mineral concentrate \(HMC\)", re.I),
    ),
    "POST_RAMP_UP_AVERAGE_NDPR_OXIDE": StudyScenario(
        "FORECAST", "annual_ndpr_oxide", "NDPR_OXIDE", "tonnes per annum", "NDPR_OXIDE", "NDPR_OXIDE",
        re.compile(rf"\bAverage annual production (?P<token>{NUMBER}) tonnes per annum of NdPr oxide\b", re.I),
    ),
    "PRODUCT_TABLE_POST_RAMP_NDPR_OXIDE": StudyScenario(
        "FORECAST", "annual_ndpr_oxide", "NDPR_OXIDE", "tonnes per annum", "NDPR_OXIDE", "NDPR_OXIDE",
        re.compile(_PRODUCT_TABLE_NDPR + rf"(?P<token>{NUMBER}) {_PRODUCT_TABLE_SEG_HRE} Total {NUMBER}"
                   + _PRODUCT_TABLE_PERIOD, re.I),
    ),
    "PRODUCT_TABLE_POST_RAMP_AGGREGATE_REO": StudyScenario(
        "FORECAST", "annual_rare_earth_oxide_products", "RARE_EARTH_OXIDE_PRODUCTS", "tonnes per annum",
        "RARE_EARTH_OXIDE_PRODUCTS", "REO",
        re.compile(_PRODUCT_TABLE_NDPR + rf"{NUMBER} {_PRODUCT_TABLE_SEG_HRE} Total (?P<token>{NUMBER})"
                   + _PRODUCT_TABLE_PERIOD, re.I),
    ),
    "TARGET_WINDOW_AVERAGE_NDPR_OXIDE": StudyScenario(
        "FORECAST", "annual_ndpr_oxide", "NDPR_OXIDE", "tpa", "NDPR_OXIDE", "NDPR_OXIDE",
        re.compile(rf"\bAverage (?P<token>{NUMBER}) tpa NdPr production during years [0-9]+-[0-9]+\b", re.I),
    ),
    "LIFE_OF_MINE_TARGET_AVERAGE_NDPR_OXIDE": StudyScenario(
        "FORECAST", "annual_ndpr_oxide", "NDPR_OXIDE", "tpa", "NDPR_OXIDE", "NDPR_OXIDE",
        re.compile(rf"{_ANNUAL_NDPR_TARGET} \((?P<token>{NUMBER}) tpa over LOM\)", re.I),
    ),
    "PFS_ANNUAL_CONTAINED_TREO_IN_MREO": StudyScenario(
        "FORECAST", "annual_contained_treo_in_mreo", "CONTAINED_TREO_IN_MREO", "tonnes per annum", "MREO", "TREO",
        re.compile(rf"\bannual production of Mixed Rare Earth Oxide \(MREO\) feedstock containing "
                   rf"(?P<qualifier>approximately )?(?P<token>{NUMBER}) tonnes of Total Rare Earth Oxides \(TREO\)", re.I),
    ),
    "DFS_ANNUAL_TREO_IN_XENOTIME_CONCENTRATE": StudyScenario(
        "FORECAST", "annual_contained_treo_in_xenotime", "CONTAINED_TREO_IN_XENOTIME_CONCENTRATE", "tpa",
        "XENOTIME_CONCENTRATE", "TREO",
        re.compile(rf"\bproduction plan forecast to produce ~?{NUMBER} tpa of xenotime concentrate at ~?{NUMBER}% "
                   rf"TREO, containing (?P<qualifier>~)?(?P<token>{NUMBER}) tpa TREO\b", re.I),
    ),
    "DFS_AVERAGE_TREO_IN_CONCENTRATE": StudyScenario(
        "FORECAST", "annual_contained_treo_in_concentrate", "CONTAINED_TREO_IN_CONCENTRATE", "tpa",
        "RARE_EARTH_CONCENTRATE", "TREO",
        re.compile(rf"\bAverage TREO production in concentrate tpa (?P<token>{NUMBER})\b", re.I),
    ),
    "DFS_AVERAGE_NDPR_IN_CONCENTRATE": StudyScenario(
        "FORECAST", "annual_reported_ndpr_in_concentrate", "REPORTED_NDPR_IN_CONCENTRATE", "tpa",
        "RARE_EARTH_CONCENTRATE", "NDPR_AS_REPORTED",
        re.compile(rf"\bAverage NdPr production in concentrate tpa (?P<token>{NUMBER})\b", re.I),
    ),
    "DFS_PEAK_ANNUAL_CONCENTRATE": StudyScenario(
        "FORECAST", "peak_annual_rare_earth_concentrate", "RARE_EARTH_CONCENTRATE", "tonnes per annum",
        "RARE_EARTH_CONCENTRATE", None,
        re.compile(rf"\bplant is forecast to produce (?P<qualifier>up to )(?P<token>{NUMBER}) tonnes per annum "
                   rf"of rare earth concentrate at an average grade of {NUMBER}% TREO\b", re.I),
    ),
    **{
        f"SCOPING_FULL_PRODUCTION_{mineral.upper()}_IN_REMC": StudyScenario(
            "FORECAST", f"annual_{mineral.lower()}_in_remc", f"{mineral.upper()}_IN_REMC", "ktpa", "REMC", None,
            re.compile(_REMC_RATE_TABLE + rf".{{0,350}}?\b{mineral} \(in REMC\) {NUMBER} {NUMBER} "
                       rf"(?P<token>{NUMBER})(?=\s)" + _REMC_RATE_PERIOD, re.I),
        ) for mineral in ("Monazite", "Xenotime")
    },
    "COMBINED_PHASES_ANNUAL_MREO_PRODUCT": StudyScenario(
        "FORECAST", "annual_mixed_rare_earth_oxide_product", "MIXED_RARE_EARTH_OXIDE_PRODUCT", "tpa",
        "MREO", None,
        re.compile(rf"\bMixed rare earth oxide Ave tpa - (?P<token>{NUMBER})\b"),
    ),
    "PRODUCTION_TARGET_AVERAGE_RARE_EARTH_CONCENTRATE": StudyScenario(
        "FORECAST", "annual_rare_earth_concentrate", "RARE_EARTH_CONCENTRATE", "ktpa", "RARE_EARTH_CONCENTRATE", None,
        re.compile(rf"\brare earth concentrate2 (?P<token>{NUMBER})ktpa\b"),
    ),
    "LIFE_OF_MINE_NDPR_IN_CONCENTRATE": StudyScenario(
        "FORECAST", "annual_reported_ndpr_in_concentrate", "REPORTED_NDPR_IN_CONCENTRATE", "t pa",
        "RARE_EARTH_CONCENTRATE", "NDPR_AS_REPORTED",
        re.compile(rf"\bNdPr \(in concentrate\) (?P<token>{NUMBER}) t pa\b"),
    ),
    "SCOPING_ANNUAL_TREO_IN_MIXED_CARBONATE": StudyScenario(
        "FORECAST", "annual_contained_treo_in_mrec", "CONTAINED_TREO_IN_MREC", "tpa", "MREC", "TREO",
        re.compile(rf"\bAnnual Production – REO Contained in Mixed Carbonate (?P<token>{NUMBER}) tpa\b"),
    ),
    "COMBINED_PHASE_LIFE_OF_MINE_REEC": StudyScenario(
        "FORECAST", "annual_rare_earth_element_concentrate", "RARE_EARTH_ELEMENT_CONCENTRATE",
        "tonnes per annum", "RARE_EARTH_ELEMENT_CONCENTRATE", None,
        re.compile(rf"\bof HMC and (?P<qualifier>about )?(?P<token>{NUMBER}) tonnes per annum "
                   rf"\(t/a\) of REEC for the 40-year project life\b"),
    ),
    **{
        f"SCOPING_ANNUAL_PRODUCT_{key}": StudyScenario(
            "FORECAST", f"annual_{key.lower()}_product", key, "tonnes per annum", key, chemistry,
            re.compile(_STUDY_ANNUAL_ROWS_HEADING + _STUDY_ANNUAL_ROWS +
                       rf" • (?P<token>{NUMBER}) tonnes of {re.escape(native)}(?= •|$)", re.I),
        ) for key, (native, _, chemistry) in _STUDY_ANNUAL_PRODUCT_ROWS.items()
    },
}
_LIFETIME = re.compile(r"\blife-of-mine MREC production tonnes (?:" + NUMBER + r")\b", re.I)


def _fingerprint(value) -> str:
    return sha256(canonical_json(value).encode()).hexdigest()


def _production_anchors(document, source_key, binding, project_name):
    native = binding["statement"]
    statement = bind_native_quote(document, source_key, native["page"], native["quote"], "STUDY_PRODUCTION_CLAUSE")
    scope = bind_native_quote(document, source_key, native["page"], native["scope_quote"], "STUDY_PRODUCTION_SCOPE")
    gap = max(statement.text_span["start"], scope.text_span["start"]) - min(
        statement.text_span["end"], scope.text_span["end"],
    )
    if gap > 160:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "STUDY_SCOPE_NOT_LOCAL_TO_PRODUCTION_CLAUSE")
    identity = binding["project_identity"]
    project = bind_native_quote(document, source_key, identity["page"], identity["quote"], "STUDY_PROJECT_IDENTITY")
    marker = re.escape(identity["marker"])
    if not marker or not all(re.match(rf"^{marker}\b", label, re.I) for label in (project_name, project.quote, binding["study"])):
        raise DocumentError("SCIENTIFIC_CONFLICT", "NATIVE_STUDY_PROJECT_IDENTITY_MISMATCH")
    return statement, scope, project


def review_bound_production_scenario(document, edition, binding, proofs, cutoff, project_name):
    """Check the printed rate, scenario, scope and temporal proof for one bound edition."""
    statement, scope, project = _production_anchors(document, edition["source_key"], binding, project_name)
    release = binding["publication"]
    publication = bind_native_quote(
        document, edition["source_key"], release["page"], release["quote"], "STUDY_PRODUCTION_PUBLICATION",
    )
    if release["date_token"] not in publication.quote:
        raise DocumentError("EVIDENCE_INSUFFICIENT", "PUBLICATION_DATE_UNBOUND")
    day = publication_calendar_date(release["date_token"].casefold())
    return _production_scenario(document, edition, binding, proofs, cutoff, day, statement, scope, project, publication)


def review_captured_production_scenario(document, edition, binding, proofs, cutoff, project_name):
    """Validate a reported engineering rate with an exact public capture and no printed day."""
    if binding["scenario"] != "REPORTED_ANNUAL_HMC_LIMIT":
        raise ValueError("Capture-only timing is reserved for the reported HMC engineering limit")
    statement, scope, project = _production_anchors(document, edition["source_key"], binding, project_name)
    return _production_scenario(document, edition, binding, proofs, cutoff, None, statement, scope, project, None)


def _production_scenario(document, edition, binding, proofs, cutoff, publication_date, statement, scope, project, publication):
    key, digest = edition["source_key"], edition["sha256"]
    anchors = (statement, scope, publication, project) if publication else (statement, scope, project)
    scenario = _SCENARIOS[binding["scenario"]]
    if scenario.role != binding["role"]:
        raise DocumentError("SCIENTIFIC_CONFLICT", "PRODUCTION_ROLE_AND_SCENARIO_MISMATCH")
    matches = list(scenario.pattern.finditer(statement.quote))
    if len(matches) != 1:
        reason = ("LIFETIME_PRODUCT_MASS_IS_NOT_ANNUAL_CONTAINED_TREO" if _LIFETIME.search(statement.quote)
                  else "EXACT_ANNUAL_TREO_PRODUCT_AND_SCENARIO_UNBOUND")
        return {"status": "REJECTED", "reason": reason, "evidence": [item.to_dict() for item in anchors]}
    match, = matches
    rate_anchor = bind_native_quote(document, key, statement.page, match[0], "STUDY_ANNUAL_RATE_VALUE")
    token = match["token"]
    qualifier = match.groupdict().get("qualifier")
    point, low, high = reported_interval(token)
    if point <= 0:
        raise DocumentError("SCIENTIFIC_CONFLICT", "ANNUAL_PRODUCTION_RATE_MUST_BE_POSITIVE")
    decision = evaluate_temporal(
        source_sha256=digest, cutoff=cutoff, observation_role=scenario.role, publication_date=publication_date,
        acquired_at=edition["acquired_at"], reacquired_at=edition["reacquired_at"], evidence=proofs,
    )
    context = {
        "scenario": binding["scenario"], "study": binding["study"],
        "product_basis": scenario.product, "chemical_basis": scenario.chemistry,
        "study_publication_date": publication_date, "role": scenario.role, "annual_rate_basis": scenario.unit,
        "source_edition_id": edition["edition_id"], "precision_qualifier": qualifier.strip() if qualifier else None,
        "printed_decimal_interval": [format(low, "f"), format(high, "f")],
        "forecast_uncertainty_interval": None,
        "scope_anchor_id": scope.anchor_id, "publication_anchor_id": publication.anchor_id if publication else None,
        "project_anchor_id": project.anchor_id, "statement_anchor_id": statement.anchor_id,
    }
    if throughput := match.groupdict().get("ore_throughput"):
        context["reported_ore_throughput"] = {"value": throughput, "unit": "Mtpa"}
    scope_id = _fingerprint([SCHEMA, binding["project_id"], binding["study"], binding["scenario"], scenario.product])
    observation = RawObservation(
        observation_id=_fingerprint([SCHEMA, scope_id, rate_anchor.anchor_id, scenario.role, token]),
        project_id=binding["project_id"], scope_id=scope_id,
        source_key=key, source_sha=digest, native_raw_id=None, id_version=SCHEMA,
        variable=scenario.quantity, quantity_kind="PRODUCTION_MASS_RATE",
        raw_value=token, raw_unit=scenario.unit, status="SHADOW", transform_version=SCHEMA,
        anchor_id=rate_anchor.anchor_id, material_basis=scenario.material, chemical_basis=scenario.chemistry,
        denominator_basis="YEAR",
        reported_publication_date=publication_date, acquisition_date=edition["acquired_at"],
        observation_role=scenario.role, original_payload=canonical_json(context),
    )
    return {
        "status": "VERIFIED_SHADOW" if decision.status == "ELIGIBLE" else "CANDIDATE",
        "reason": "NATIVE_ANNUAL_STUDY_RATE_VERIFIED" if decision.status == "ELIGIBLE" else decision.reason,
        "evidence": [item.to_dict() for item in (rate_anchor, *anchors)], "source_url": edition["url"],
        "temporal_decision": decision.to_dict(), "temporal_evidence": [asdict(item) for item in proofs],
        "scenario_context": context, "raw_observation": observation.to_dict(),
    }


def _select_shadows(rows):
    grouped = defaultdict(list)
    for row in rows:
        if row["status"] == "VERIFIED_SHADOW":
            raw = row["raw_observation"]
            grouped[raw["source_sha"], raw["scope_id"]].append(row)
    selected = set()
    for choices in grouped.values():
        quantities = {choice["raw_observation"]["raw_value"] for choice in choices}
        if len(quantities) == 1:
            selected.add(min(choice["raw_observation"]["observation_id"] for choice in choices))
        else:
            for choice in choices:
                choice.update(status="SCIENTIFIC_CONFLICT", reason="SAME_EDITION_SCENARIO_RATES_DISAGREE")
    return sorted(selected)


def _production_forecast_review(profile: Path, sources: Path, assets: Path, bindings: Path) -> dict:
    settings = load_profile(profile)
    cutoff = settings.research_cutoff.isoformat()
    registry = {project.project_id: project.name for project in load_registry(settings.registry_path).projects}
    manifest_bytes, binding_bytes = sources.read_bytes(), bindings.read_bytes()
    manifest_sha = sha256(manifest_bytes).hexdigest()
    manifest, spec = json.loads(manifest_bytes), json.loads(binding_bytes)
    if (spec["schema"] != SCHEMA or spec["source_manifest_sha256"] != manifest_sha
            or manifest["schema"] != SOURCE_SCHEMA
            or (manifest["profile_id"], manifest["cutoff"], manifest["timezone"])
            != (settings.profile_id, cutoff, settings.timezone.key)):
        raise ValueError("Production study bindings and exact source profile differ")
    cases = spec["cases"]
    if not cases or len({row["case_id"] for row in cases}) != len(cases):
        raise ValueError("Production study cases require unique identities")
    if any(item["project_id"] not in registry or item["scenario"] not in _SCENARIOS for item in cases):
        raise ValueError("Production study cases require registered Projects and declared scenarios")

    editions = {item["receipt_sha256"]: item for item in manifest["editions"]}
    required = {}
    for case in cases:
        digest = case["source_sha256"]
        required[digest] = max(required.get(digest, 0), *(case[name]["page"] for name in (
            "statement", "publication", "project_identity",
        )))
    content, cache = ContentStore(assets), DocumentCache()
    views, capture_proofs, rows = {}, {}, []
    for binding in cases:
        project, digest, capture = (binding[key] for key in ("project_id", "source_sha256", "receipt_sha256"))
        row = {"case_id": binding["case_id"], "project_id": project, "source_sha256": digest,
               "receipt_sha256": capture, "study": binding["study"], "role": binding["role"],
               "scenario": binding["scenario"], "formal_selection": False, "formal_mcda": False}
        try:
            edition = editions.get(capture)
            if edition is None:
                raise DocumentError("SOURCE_UNAVAILABLE", "IMMUTABLE_STUDY_EDITION_MISSING")
            if edition["sha256"] != digest or project not in edition["project_ids"] or edition["kind"] != "pdf":
                raise DocumentError("SCIENTIFIC_CONFLICT", "STUDY_EDITION_OR_PROJECT_MISMATCH")
            if capture not in capture_proofs:
                capture_proofs[capture] = validate_edition_proofs(content, edition, settings.timezone)
            proofs = capture_proofs[capture]
            if not proofs:
                raise DocumentError("EVIDENCE_INSUFFICIENT", "STUDY_EXACT_PUBLIC_PROOF_MISSING")
            if digest not in views:
                views[digest] = cache.pdf(content.read(digest), digest, required[digest])
            row.update(review_bound_production_scenario(views[digest], edition, binding, proofs, cutoff, registry[project]))
        except DocumentError as error:
            row.update(status=error.outcome, reason=str(error))
        except OSError:
            row.update(status="SOURCE_UNAVAILABLE", reason="SOURCE_OR_PROOF_BYTES_UNAVAILABLE")
        except IntegrityError:
            row.update(status="SCIENTIFIC_CONFLICT", reason="SOURCE_OR_PROOF_DIGEST_MISMATCH")
        except KeyError:
            row.update(status="CODE_ERROR", reason="STUDY_BINDING_OR_RECEIPT_REQUIRED_FIELD_MISSING")
        rows.append(row)

    selected = _select_shadows(rows)
    statuses = Counter(row["status"] for row in rows)
    if statuses["SCIENTIFIC_CONFLICT"] or statuses["CODE_ERROR"]:
        status = "FAIL"
    elif not selected or any(statuses.get(state) for state in ("SOURCE_UNAVAILABLE", "EVIDENCE_INSUFFICIENT", "CANDIDATE")):
        status = "BLOCKED"
    else:
        status = "PASS"
    result = {
        "schema": SCHEMA, "scope": "CENSUS_RESEARCH_SHADOW", "source_manifest_sha256": manifest_sha,
        "bindings_sha256": sha256(binding_bytes).hexdigest(), "profile_sha256": settings.sha256,
        "research_cutoff": cutoff, "timezone": settings.timezone.key,
        "status": status,
        "counts_by_state": dict(statuses), "cases": rows, "shadow_selected_observation_ids": selected,
        "native_document_count": len(views), "native_pages_decoded": sum(len(view.pages) for view in views.values()),
        "native_runtime": next(iter(views.values())).runtime if views else None,
        "formal_observations": 0, "formal_census_cells": 0, "formal_mcda_criteria": 0,
    }
    return result


def review_production_forecasts(profile: Path, sources: Path, assets: Path, bindings: Path, out: Path) -> dict:
    """Read exact PDF editions without writing a formal release or selection store."""
    if out.resolve().is_relative_to(assets.resolve()) or out.resolve() in {
        path.resolve() for path in (profile, sources, bindings)
    }:
        raise ValueError("Forecast receipt requires an output path separate from locked inputs")
    result = _production_forecast_review(profile, sources, assets, bindings)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(canonical_json(result) + "\n", encoding="utf-8")
    return result


def _file_sha256(path):
    return sha256(path.read_bytes()).hexdigest()


def _literal(view, span):
    page, (first, last) = span["page"], span["lines"]
    actual = " ".join(" ".join(view.locate(page, line=line).text for line in range(first, last + 1)).split())
    if actual.count(span["contains"]) != 1:
        raise ValueError(f"Independent forecast excerpt differs at page {page}, lines {first}–{last}")
    return {"physical_page": page, "first_line": first, "last_line": last, "excerpt": span["contains"],
            "layout_sha256": sha256(actual.encode()).hexdigest()}


def _deferred_original(row, expected, approved):
    return (
        row["source_sha256"] == expected["source_sha256"]
        and row["source_sha256"] in approved
        and row["status"] == "SOURCE_UNAVAILABLE"
        and row["reason"] == "SOURCE_OR_PROOF_BYTES_UNAVAILABLE"
    )


def verify_forecast_context(production, frozen_sources, assets, oracle_path, *, deferred_originals=()):
    """Corroborate shadow values with independently pinned source rows and notes."""
    manifest = json.loads(frozen_sources.read_bytes())
    oracle = json.loads(oracle_path.read_bytes())
    scope = {
        "native-production-forecast-context-oracle-v1": "FIXED_144",
        "native-production-forecast-context-oracle-v2": "FIXED_NATIVE_EDITION",
        "native-production-forecast-context-oracle-v3": "FIXED_NATIVE_EDITION",
        "native-production-forecast-context-oracle-v4": "FIXED_NATIVE_EDITION",
    }.get(oracle["schema"])
    if scope is None:
        raise ValueError("Unknown forecast context oracle")
    if production["source_manifest_sha256"] != _file_sha256(frozen_sources):
        raise ValueError("Forecast source lineage differs from the independent oracle input")
    cases = {row["case_id"]: row for row in production["cases"]}
    content, cache, views, confirmed = ContentStore(assets), DocumentCache(), {}, []
    deferred = []
    for expected in oracle["cases"]:
        digest = expected["source_sha256"]
        row = cases[expected["case_id"]]
        if scope == "FIXED_NATIVE_EDITION" and any(row[key] != expected[key] for key in (
            "project_id", "study", "scenario", "receipt_sha256",
        )):
            raise ValueError(f"Original forecast project, study, scenario or edition disagrees: {expected['case_id']}")
        if _deferred_original(row, expected, deferred_originals):
            deferred.append(row["case_id"])
            continue
        raw = row.get("raw_observation")
        if row["status"] != "VERIFIED_SHADOW" or raw is None:
            raise ValueError(f"Expected source forecast did not qualify: {expected['case_id']}")
        if digest not in views:
            required = max(span["page"] for item in oracle["cases"] if item["source_sha256"] == digest
                           for span in item["spans"])
            views[digest] = cache.pdf(content.read(digest), digest, required)
        pins = ("role", "amount", "native_unit", "material", "chemistry", "date", "source_sha256")
        columns = ("observation_role", "raw_value", "raw_unit", "material_basis", "chemical_basis",
                   "reported_publication_date", "source_sha")
        source, = (item for item in manifest["editions"] if item["receipt_sha256"] == row["receipt_sha256"]
                   and item["sha256"] == digest and row["project_id"] in item["project_ids"])
        proofs = validate_edition_proofs(content, source, ZoneInfo(manifest["timezone"]))
        temporal = evaluate_temporal(
            source_sha256=digest, observation_role=expected["role"], cutoff=manifest["cutoff"],
            publication_date=expected["date"], acquired_at=source["acquired_at"], reacquired_at=source["reacquired_at"],
            evidence=proofs,
        )
        if not (tuple(raw[key] for key in columns) == tuple(expected[key] for key in pins)
                and proofs and temporal.status == "ELIGIBLE"
                and canonical_json(temporal.to_dict()) == canonical_json(row["temporal_decision"])
                and not row["formal_selection"] and not row["formal_mcda"]
                and raw["status"] == "SHADOW" and raw["denominator_basis"] == "YEAR"
                and raw["effective_date"] is None and raw["event_date"] is None):
            raise ValueError(f"Original forecast quantity, role, basis or date disagrees: {expected['case_id']}")
        confirmed.append({key: expected[key] for key in ("case_id", *pins, "period")} | {
            "project_id": row["project_id"], "source_url": source["url"], "receipt_sha256": source["receipt_sha256"],
            "state": "SHADOW", "observation_id": raw["observation_id"],
            "source_spans": [_literal(views[digest], span) for span in expected["spans"]],
        } | {key: expected[key] for key in ("period_display",) if key in expected})
    negative = oracle["negative"]
    row = cases[negative["case_id"]]
    if _deferred_original(row, negative, deferred_originals):
        deferred.append(row["case_id"])
        negative_result = {"reason": row["reason"], "source_sha256": negative["source_sha256"]}
    elif row["status"] != "REJECTED" or row["reason"] != "LIFETIME_PRODUCT_MASS_IS_NOT_ANNUAL_CONTAINED_TREO":
        raise ValueError("Life-of-mine product mass is not an annual contained TREO observation")
    else:
        negative_result = {"reason": row["reason"], "source_sha256": negative["source_sha256"],
                           "source_span": _literal(views[negative["source_sha256"]], negative)}
    return {
        "schema": oracle["schema"], "scope": scope, "status": "BLOCKED" if deferred else "PASS",
        "source_manifest_sha256": _file_sha256(frozen_sources), "oracle_sha256": _file_sha256(oracle_path),
        "cases": confirmed, "negative": negative_result,
        **({"deferred_cases": deferred} if deferred else {}),
        "native_pdf_opens": len(views), "native_pages_decoded": sum(len(view.pages) for view in views.values()),
        "new_observations": 0, "formal_census": 0, "formal_mcda": 0,
    }


_DISPLAY_PRODUCT = {
    "REPORTED_ANNUAL_HMC_LIMIT": ("heavy mineral concentrate", "Heavy mineral concentrate (HMC)"),
    "BASE_CASE_LIFE_OF_MINE_AVERAGE": ("contained TREO in MREC", "Contained TREO in MREC"),
    "NOMINAL_PROCESSING_CAPACITY": ("MREC containing", "Contained TREO in MREC"),
    "BASE_CASE_WET_FLOTATION_CONCENTRATE": (
        "heavy rare earth enriched flotation concentrate", "Heavy rare earth enriched flotation concentrate (wet)",
    ),
    "POST_RAMP_UP_AVERAGE_NDPR_OXIDE": ("NdPr oxide", "NdPr oxide"),
    "PRODUCT_TABLE_POST_RAMP_NDPR_OXIDE": ("NdPr Oxide", "NdPr oxide"),
    "PRODUCT_TABLE_POST_RAMP_AGGREGATE_REO": ("Average REO*", "Rare earth oxide products (aggregate)"),
    "TARGET_WINDOW_AVERAGE_NDPR_OXIDE": ("NdPr oxide", "NdPr oxide"),
    "LIFE_OF_MINE_TARGET_AVERAGE_NDPR_OXIDE": ("NdPr oxide", "NdPr oxide"),
    "PFS_ANNUAL_CONTAINED_TREO_IN_MREO": ("Mixed Rare Earth Oxide (MREO) feedstock", "Contained TREO in mixed rare earth oxide feedstock"),
    "DFS_ANNUAL_TREO_IN_XENOTIME_CONCENTRATE": ("xenotime concentrate", "Xenotime concentrate"),
    "DFS_AVERAGE_TREO_IN_CONCENTRATE": ("TREO production in concentrate", "Contained TREO in rare earth concentrate"),
    "DFS_AVERAGE_NDPR_IN_CONCENTRATE": ("NdPr production in concentrate", "NdPr in rare earth concentrate, as reported"),
    "DFS_PEAK_ANNUAL_CONCENTRATE": ("rare earth concentrate", "Rare earth concentrate"),
    "SCOPING_FULL_PRODUCTION_MONAZITE_IN_REMC": ("Monazite (in REMC)", "Monazite in rare earth mineral concentrate"),
    "SCOPING_FULL_PRODUCTION_XENOTIME_IN_REMC": ("Xenotime (in REMC)", "Xenotime in rare earth mineral concentrate"),
    "COMBINED_PHASES_ANNUAL_MREO_PRODUCT": ("Mixed rare earth oxide", "Mixed rare earth oxide product"),
    "PRODUCTION_TARGET_AVERAGE_RARE_EARTH_CONCENTRATE": ("rare earth concentrate", "Rare earth concentrate"),
    "LIFE_OF_MINE_NDPR_IN_CONCENTRATE": ("NdPr (in concentrate)", "NdPr in rare earth mineral concentrate, as reported"),
    "SCOPING_ANNUAL_TREO_IN_MIXED_CARBONATE": ("REO Contained in Mixed Carbonate", "Contained TREO in mixed rare earth carbonate"),
    "COMBINED_PHASE_LIFE_OF_MINE_REEC": ("REEC", "Rare earth element concentrate (REEC)"),
    **{f"SCOPING_ANNUAL_PRODUCT_{key}": (native, label)
       for key, (native, label, _) in _STUDY_ANNUAL_PRODUCT_ROWS.items()},
}
_DISPLAY_PERIOD = {
    "REPORTED_ANNUAL_HMC_LIMIT": ("annual upper limit", "As-reported annual upper limit once operational"),
    "DFS_PEAK_ANNUAL_CONCENTRATE": ("peak", "Peak annual production in the Stage 1 plan"),
    "SCOPING_FULL_PRODUCTION_MONAZITE_IN_REMC": ("full production", "Average annual monazite in REMC during full production"),
    "SCOPING_FULL_PRODUCTION_XENOTIME_IN_REMC": ("full production", "Average annual xenotime in REMC during full production"),
    "BASE_CASE_LIFE_OF_MINE_AVERAGE": (
        "life-of-mine annual average", "Base case life-of-mine annual average, including ramp-up and scheduling",
    ),
    "NOMINAL_PROCESSING_CAPACITY": (
        "nominal 8.0 Mtpa processing rate", "Nominal design rate at 8.0 Mtpa processing capacity",
    ),
    "BASE_CASE_WET_FLOTATION_CONCENTRATE": ("selected base case", "PFS base case, averaging window unspecified"),
    **{f"SCOPING_ANNUAL_PRODUCT_{key}": ("annual production", "Annual forecast in the reported ore-throughput scenario")
       for key in _STUDY_ANNUAL_PRODUCT_ROWS},
}


def forecast_display_labels(scenario):
    """Return display labels for a source-validated study scenario."""
    product = _DISPLAY_PRODUCT[scenario][1]
    period = _DISPLAY_PERIOD.get(scenario)
    return product, period[1] if period else ""


def _display_quote(anchor, spans, token):
    if token in anchor["quote"]:
        return anchor["quote"], anchor["locator"]
    matching = [span for span in spans if token in span["excerpt"]]
    if len(matching) != 1:
        raise ValueError(f"Forecast display token lacks a unique native witness: {token}")
    span, = matching
    return (span["excerpt"], f"PDF page {span['physical_page']}, native layout lines "
            f"{span['first_line']}–{span['last_line']}")


def _ndpr_note_cases(spec, cases, reviewed):
    note = spec.get("ndpr_only_notes")
    if note is None:
        return frozenset()
    ids = note["case_ids"]
    eligible = {case["case_id"] for case in reviewed}
    if note["schema"] != NDPR_ONLY_NOTE_SCHEMA or len(ids) != len(set(ids)) or not set(ids) <= eligible:
        raise ValueError("NdPr-only notes require distinct independently reviewed annual forecasts")
    for case_id in ids:
        case = cases[case_id]
        context = case["scenario_context"]
        if context["chemical_basis"] != "NDPR_OXIDE" or context["product_basis"] != "NDPR_OXIDE":
            raise ValueError("NdPr-only Census note cannot re-label other production basis")
        if any(_paired_annual_treo(case, other) for other in cases.values()):
            raise ValueError("NdPr-only Census notes cannot suppress a reported annual TREO or REO rate")
    return frozenset(ids)


def _paired_annual_treo(left, right):
    return (
        right["source_sha256"] == left["source_sha256"] and right["study"] == left["study"]
        and right["status"] == "VERIFIED_SHADOW"
        and right["scenario_context"]["chemical_basis"] in {"TREO", "REO"}
    )


def forecast_display_facts(profile: Path, sources: Path, assets: Path, bindings: Path, *,
                           oracle_path: Path) -> tuple[DisplayFact, ...]:
    """Project independently corroborated study context into display-only fields."""
    from .census_display import DisplayFact

    if _file_sha256(oracle_path) not in {
        _CONTEXT_ORACLE_SHA256, _CONTEXT_ORACLE_V2_SHA256, _CONTEXT_ORACLE_V3_SHA256, _CONTEXT_ORACLE_V4_SHA256,
    }:
        raise ValueError("Forecast display requires the registered independent native context oracle")
    production = _production_forecast_review(profile, sources, assets, bindings)
    spec = json.loads(bindings.read_bytes())
    deferred = spec.get("deferred_original_sha256", [])
    permitted = {row["source_sha256"] for row in production["cases"]}
    if not isinstance(deferred, list) or any(not isinstance(sha, str) or sha not in permitted for sha in deferred):
        raise ValueError("Deferred study originals must identify a bound source SHA")
    verified = verify_forecast_context(production, sources, assets, oracle_path, deferred_originals=frozenset(deferred))
    by_case = {row["case_id"]: row for row in production["cases"]}
    note_cases = _ndpr_note_cases(spec, by_case, verified["cases"])
    facts = []
    for case in verified["cases"]:
        row = by_case[case["case_id"]]
        if case["observation_id"] not in production["shadow_selected_observation_ids"]:
            raise ValueError("Forecast document proof is ambiguous within its source scope")
        anchor = row["evidence"][0]
        date = case["date"]
        scenario = row["scenario"]
        qualifier = row["scenario_context"]["precision_qualifier"]
        context = {
            "as_reported_at": date, "source_kind": "pdf", "temporal_status": "ELIGIBLE",
            "temporal_decision_id": row["temporal_decision"]["decision_id"],
            "scenario": scenario, "period": case["period"], "material_basis": case["material"],
            "chemical_basis": case["chemistry"] or "UNKNOWN_CONTEXT", "study": row["study"],
            "raw_observation_id": case["observation_id"], "precision_qualifier": qualifier or "UNREPORTED",
            "forecast_uncertainty": "UNREPORTED",
            "source_scope": verified["scope"] if "period_display" in case else "FIXED_144",
        }
        common = {
            "project_id": case["project_id"], "source_sha256": case["source_sha256"],
            "source_capture_sha256": case["receipt_sha256"], "source_url": case["source_url"],
            "publication_date": date, "scope": row["study"], "subject_id": row["raw_observation"]["scope_id"],
            "data_role": case["role"], "context": context,
        }
        product_token, product_value = _DISPLAY_PRODUCT[scenario]
        period_token, period_value = case["period_display"] if "period_display" in case else _DISPLAY_PERIOD[scenario]
        product_quote, product_locator = _display_quote(anchor, case["source_spans"], product_token)
        period_quote, period_locator = _display_quote(anchor, case["source_spans"], period_token)
        rate_value = " ".join(part for part in (qualifier, case["amount"], case["native_unit"]) if part)
        annual = common
        if case["case_id"] in note_cases:
            annual = {**common, "context": {**context, "research_method_flag": NDPR_ONLY_NOTE,
                                           "note_policy": NDPR_ONLY_NOTE_SCHEMA}}
        facts.extend((
            DisplayFact(field_id="forecast_product_and_basis", value=product_value, raw_token=product_token,
                        raw_unit="", locator=product_locator, quote=product_quote, **common),
            DisplayFact(field_id="forecast_scenario_or_period", value=period_value, raw_token=period_token,
                        raw_unit="", locator=period_locator, quote=period_quote, **common),
            DisplayFact(field_id="forecast_annual_rate_as_reported", value=rate_value, raw_token=case["amount"],
                        raw_unit=case["native_unit"], locator=anchor["locator"], quote=anchor["quote"], **annual),
        ))
    return tuple(facts)


# Public entry points for evidence-bound Census readback.
PRODUCTION_SCENARIOS = _SCENARIOS
