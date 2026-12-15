"""Bind parsed resources to their original editions, scope, and observation evidence."""

from dataclasses import dataclass, replace
from decimal import Decimal
import json

from .contracts import (
    Entity, EvidenceAnchor, NormalizedObservation, RawObservation, ResourceScope, Source, ValidatedObservation,
)
from .contracts.temporal import TemporalDecision, TemporalEvidence, evaluate_temporal
from .documents import DocumentError
from .comparability import TOTAL_REO_15
from .observations import digest
from .research_inputs import CENSUS_RESOURCE_USE, NATIVE_RESOURCE_CANDIDATE
from .resource_adjudication import (
    PRIMARY_REPORTED_CUTOFF, cutoff_identity, publication_bound_origin, reaffirmed_estimate, reported_primary_cutoff,
)
from .resource_basis import HEAVY_MINERAL_RULE
from .resource_extraction import STRATEGIES
from .resource_measurements import PRINTED_PRECISION_EVIDENCE, ResourceCell, ResourceStatement
from .resource_policy import (
    EFFECTIVE_DATE_BY_PUBLICATION, EFFECTIVE_DATE_PUBLICATION_RULE, ESTIMATE_DATE_UPPER_BOUND,
    NON_TREO_CUTOFF_ANALYTES, resource_method_context,
)
from .resource_statement_binding import located_statement_quote
from .resource_statement_text import reported_cutoff_matches
from .resource_sources import CapturedSource, NATIVE_STRATEGY, describe_document_error


@dataclass(frozen=True)
class Measurement:
    raw: RawObservation
    candidate: NormalizedObservation
    anchor: EvidenceAnchor
    validation: ValidatedObservation

    def science(self, payload: dict | None = None) -> dict:
        if payload is None:
            payload = json.loads(self.raw.original_payload)
        row = {
            "observation_id": self.raw.observation_id, "project_id": self.raw.project_id,
            "scope_id": self.raw.scope_id, "statement_id": self.raw.statement_id,
            "source_sha256": self.raw.source_sha, "variable": self.raw.variable,
            "raw_value": self.raw.raw_value, "raw_unit": self.raw.raw_unit,
            "value": self.candidate.value, "unit": self.candidate.unit,
            "page": self.anchor.page, "table": self.anchor.table, "row": self.anchor.row,
            "column": self.anchor.column, "effective_date": self.raw.effective_date,
            "publication_date": self.raw.reported_publication_date,
            "material_basis": self.raw.material_basis, "chemical_basis": self.raw.chemical_basis,
            "category": self.raw.category, "cutoff_grade": payload["cutoff_grade"],
            "cutoff_unit": payload["cutoff_unit"], "cutoff_analyte": payload["cutoff_analyte"],
            "date_basis": payload["date_basis"], "method": payload["extraction_strategy"],
            "outcome": self.validation.outcome, "reason": self.validation.reason,
        }
        if review := payload.get("reviewed_oxide_table"):
            row.update(anchor_id=self.anchor.anchor_id, quote=self.anchor.quote,
                       denominator_basis=self.raw.denominator_basis, reviewed_oxide_table=review)
            if conflict := payload.get("same_statement_precision_conflict"):
                row["same_statement_precision_conflict"] = conflict
        if {"effective_date_upper_bound", "reported_cutoff_evidence", "chemical_reconciliation",
            "reaffirmed_estimate_evidence", "reported_base_cutoff_evidence", "resource_chemistry_evidence",
            "heavy_mineral_conversion"} & payload.keys():
            row.update(resource_method_context(payload, self.raw.category))
        if PRINTED_PRECISION_EVIDENCE in payload:
            row[PRINTED_PRECISION_EVIDENCE] = payload[PRINTED_PRECISION_EVIDENCE]
        return row


@dataclass(frozen=True)
class BoundStatement:
    project: Entity
    source: Source
    scope: ResourceScope
    statement_id: str
    statement: ResourceStatement
    decision: TemporalDecision
    measurements: tuple[Measurement, ...]
    research_use: str | None = None
    case_id: str | None = None


def _method_payload(statement):
    fields = {}
    flags = set(statement.research_flags)
    if statement.estimate_date_evidence:
        flags.add(ESTIMATE_DATE_UPPER_BOUND)
        fields.update(effective_date_upper_bound=statement.effective_date_upper_bound,
                      estimate_date_evidence=statement.estimate_date_evidence)
    if statement.reported_cutoff_evidence:
        fields["reported_cutoff_evidence"] = statement.reported_cutoff_evidence
    if statement.chemical_reconciliation:
        fields["chemical_reconciliation"] = statement.chemical_reconciliation
    fields.update({key: value for key, value in (
        ("reaffirmed_estimate_evidence", statement.reaffirmed_estimate_evidence),
        ("reported_base_cutoff_evidence", statement.reported_base_cutoff_evidence),
        ("resource_chemistry_evidence", statement.chemistry_evidence),
    ) if value is not None})
    if flags:
        fields["research_flags"] = sorted(flags)
    return fields


def _normalization_payload(cell, observation_id):
    if cell.material_correction:
        return {"formula": cell.material_correction["formula"], "input_observation_ids": [observation_id]}
    if cell.chemical_correction:
        return {"formula": cell.chemical_correction["formula"], "input_observation_ids": [observation_id]}
    return {"formula": "reported_value * factor", "factor": cell.factor, "input_observation_ids": [observation_id]}


def _normalized_bases(cell, raw):
    if cell.material_correction:
        return "WHOLE_ORE", "WHOLE_ORE", HEAVY_MINERAL_RULE
    version = "cerium-statement-reconciliation-v1" if cell.chemical_correction else "exact-reported-unit-conversion-v1"
    return raw.material_basis, raw.denominator_basis, version


def _make_cell(
    cell: ResourceCell, statement: ResourceStatement, project: Entity, source: Source,
    scope: ResourceScope, statement_id: str, binding: dict, decision: TemporalDecision,
    proofs: tuple[TemporalEvidence, ...], rules_sha: str, reacquired_at: str | None,
) -> Measurement:
    identity = [source.sha256, statement_id, cell.variable, cell.page, cell.table, cell.row, cell.column, cell.token]
    observation_id = digest(["fresh-resource-observation-v1", identity])
    native = binding["strategy"] == NATIVE_STRATEGY
    exact_locator = ((cell.evidence_context or {}).get("native_table_binding") or {}).get("value_anchor", {})
    locator = f"physical PDF page {cell.page}; {cell.table}; {cell.row}; {cell.column}"
    if native and exact_locator.get("locator"):
        locator = f"{exact_locator['locator']}; {cell.table}; {cell.row}; {cell.column}"
    anchor = EvidenceAnchor(
        anchor_id=digest(["fresh-resource-anchor-v1", source.source_key, identity]),
        source_key=source.source_key, source_sha=source.sha256, page=cell.page,
        locator=locator,
        table=cell.table, row=cell.row, column=cell.column, quote=cell.quote,
        role="REPORTED_RESOURCE_VALUE",
    )
    material = cell.material_basis if native else "WHOLE_ORE"
    denominator = cell.denominator_basis if native else (
        "WHOLE_ORE" if cell.variable == "grade" or cell.variable.endswith("_ppm") else None
    )
    declared_use = binding.get("research_use", NATIVE_RESOURCE_CANDIDATE)
    if native and (cell.evidence_context or {}).get("native_table_binding", {}).get("reviewed_composition_component") is True:
        declared_use = CENSUS_RESOURCE_USE
    raw = RawObservation(
        observation_id=observation_id, id_version="fresh-resource-observation-v1",
        project_id=project.entity_id, scope_id=scope.scope_id,
        source_key=source.source_key, source_sha=source.sha256,
        variable=cell.variable, raw_value=cell.token, raw_unit=cell.raw_unit,
        material_basis=material, chemical_basis=cell.chemical_basis if native else cell.chemical_basis or "TREO",
        denominator_basis=denominator,
        statement_id=statement_id, category=statement.category,
        effective_date=statement.effective_date, reported_publication_date=source.publication_date,
        status="REPORTED", transform_version=binding["strategy"], anchor_id=anchor.anchor_id,
        original_payload={
            "reporting_standard": statement.reporting_standard if native else "JORC 2012",
            "resource_category": statement.category,
            "cutoff_grade": statement.cutoff, "cutoff_unit": statement.cutoff_unit, "cutoff_analyte": statement.cutoff_analyte,
            "date_basis": _date_basis(statement),
            "statement_context": [{"physical_page": page, "quote": text} for page, text in statement.context],
            **(cell.evidence_context or {}),
            **_method_payload(statement),
            **({"chemical_correction": cell.chemical_correction} if cell.chemical_correction is not None else {}),
            **({"heavy_mineral_conversion": cell.material_correction} if cell.material_correction else {}),
            **({
                "research_use": declared_use,
                "resource_class": statement.resource_class,
                "treo_members": statement.treo_members,
            } if native else {}),
            **({"reported_chemical_label": statement.reported_chemical_label}
               if statement.reported_chemical_label is not None else {}),
            "extraction_strategy": binding["strategy"],
            "normalization": _normalization_payload(cell, observation_id),
        },
    )
    candidate_id = digest(["fresh-resource-normalization-v1", observation_id, cell.value, cell.normalized_unit])
    material, denominator, transform = _normalized_bases(cell, raw)
    candidate = NormalizedObservation(
        candidate_id=candidate_id, observation_id=observation_id,
        value=cell.value, unit=cell.normalized_unit, material_basis=material,
        chemical_basis=(cell.chemical_correction or {}).get("normalized_chemical_basis", raw.chemical_basis),
        denominator_basis=denominator, transform_version=transform,
    )
    outcome_by_date = {"ELIGIBLE": "VALIDATED", "CANDIDATE": "EVIDENCE_INSUFFICIENT",
                       "INELIGIBLE": "AFTER_CUTOFF", "CONFLICT": "SCIENTIFIC_CONFLICT"}
    if cell.conflict:
        outcome, reason = "SCIENTIFIC_CONFLICT", cell.conflict
    elif cell.evidence_issue:
        outcome, reason = "EVIDENCE_INSUFFICIENT", cell.evidence_issue
    else:
        outcome = outcome_by_date[decision.status]
        reason = "EXACT_SOURCE_AND_RESOURCE_EVIDENCE" if outcome == "VALIDATED" else decision.reason
    comparable = outcome == "VALIDATED"
    validation = ValidatedObservation(
        validation_id=digest(["fresh-resource-validation-v1", candidate_id, rules_sha, decision.decision_id, outcome, reason]),
        candidate_id=candidate_id, cutoff=decision.cutoff, rules_sha=rules_sha, outcome=outcome,
        reason=reason, comparable=comparable, evidence_anchor_ids=(anchor.anchor_id,),
        temporal_evidence=proofs, temporal_decision_id=decision.decision_id, reacquired_at=reacquired_at,
    )
    return Measurement(raw, candidate, anchor, validation)


def _date_basis(statement):
    if statement.reaffirmed_estimate_evidence and statement.effective_date:
        return "ORIGINAL_ESTIMATE_EFFECTIVE_DATE_FROM_REAFFIRMATION"
    if statement.effective_date:
        return "EFFECTIVE_DATE_FROM_DOCUMENT"
    if statement.effective_date_upper_bound:
        return ESTIMATE_DATE_UPPER_BOUND
    return "ISSUER_DISCLOSURE_WITH_EFFECTIVE_DATE_UNREPORTED"


def edition_statement_id(scope: ResourceScope, source_sha: str, effective_date, publication_date) -> str:
    """A restatement retains its own edition even when both documents refer to one estimate."""
    return digest(["fresh-resource-statement-v1", scope.scope_id, source_sha, effective_date, publication_date])


def _bound_statement(
    statement: ResourceStatement, project: Entity, source: Source, binding: dict, proofs,
    cutoff: str, rules_sha: str, reacquired_at: str | None,
) -> BoundStatement:
    proof = statement.estimate_date_evidence or {}
    policy = proof.get("estimate_publication_policy")
    origin = publication_bound_origin(statement.reaffirmed_estimate_evidence, proof, source.sha256, source.publication_date)
    if policy == EFFECTIVE_DATE_PUBLICATION_RULE:
        statement = replace(statement, research_flags=tuple(sorted({*statement.research_flags, EFFECTIVE_DATE_BY_PUBLICATION})))
    native = binding["strategy"] == NATIVE_STRATEGY
    scope_cutoff = format(Decimal(statement.cutoff).normalize(), "f") if statement.cutoff is not None else None
    if native:
        materials = {"WHOLE_ORE" if cell.material_correction else cell.material_basis for cell in statement.measurements}
        material = materials.pop() if len(materials) == 1 else None
    else:
        material = "WHOLE_ORE"
    scope_id = digest(["fresh-resource-scope-v1", project.entity_id, statement.scope, statement.category,
                       scope_cutoff, statement.cutoff_unit, statement.cutoff_analyte, material])
    scope = ResourceScope(scope_id=scope_id, project_id=project.entity_id, name=statement.scope)
    statement_id = edition_statement_id(scope, source.sha256, statement.effective_date, source.publication_date)
    decision = evaluate_temporal(
        source_sha256=source.sha256, cutoff=cutoff, publication_date=source.publication_date,
        acquired_at=source.acquired_at, reacquired_at=reacquired_at,
        effective_date=statement.effective_date, reported_publication_date=source.publication_date,
        historical_date_upper_bound=statement.effective_date_upper_bound,
        historical_bound_publication_rule=policy, historical_bound_origin=origin,
        evidence=proofs,
    )
    measurements = tuple(
        _make_cell(cell, statement, project, source, scope, statement_id, binding, decision, proofs, rules_sha, reacquired_at)
        for cell in statement.measurements
    )
    use = binding.get("research_use", NATIVE_RESOURCE_CANDIDATE) if native else None
    return BoundStatement(project, source, scope, statement_id, statement, decision, measurements, use, binding["case_id"])


def _with_image_chemistry(cell, evidence):
    context = cell.evidence_context
    native = context["native_table_binding"]
    issue = "TREO_CHEMICAL_DEFINITION_UNBOUND"
    remaining = [flag for flag in native["contextual_holds"] if flag != issue]
    chemistry = cell.chemical_basis
    if cell.variable == "ore_mt" and chemistry is None and cell.material_basis == "WHOLE_ORE":
        chemistry = "TREO"
    return replace(
        cell, chemical_basis=chemistry,
        evidence_issue=(remaining[0] if remaining else None) if cell.evidence_issue == issue else cell.evidence_issue,
        evidence_context={**context, "native_table_binding": {**native, "contextual_holds": remaining},
                          "treo_image_context": evidence},
    )


def _review_image(statement: ResourceStatement, image_review: dict, capture: CapturedSource, case: dict) -> ResourceStatement:
    if not statement.primary:
        return statement
    from .composition_review import verify_treo_image_context

    try:
        members, evidence = verify_treo_image_context(capture.pdf.pages, statement, image_review, capture.content)
    except DocumentError as error:
        case["composition_extraction"] = {"outcome": error.outcome, "reason": str(error)}
        field = "conflict" if error.outcome == "SCIENTIFIC_CONFLICT" else "evidence_issue"
        return replace(statement, measurements=tuple(
            replace(cell, **{field: str(error)}) for cell in statement.measurements
        ))
    case["composition_extraction"] = {"outcome": "VERIFIED_NATIVE_IMAGE_MEMBER_COLUMNS"}
    return replace(
        statement, treo_members=members,
        context=statement.context + tuple((image_review["physical_page"], image_review[key])
                                         for key in ("statement_quote", "definition_quote")),
        measurements=tuple(_with_image_chemistry(cell, evidence) for cell in statement.measurements),
    )


def _bind_composition(statement: ResourceStatement, binding: dict, capture: CapturedSource, case: dict) -> ResourceStatement:
    from .composition_extraction import classified_total_oxides
    from .composition_review import corroborated_aggregate

    try:
        components = classified_total_oxides(capture.pdf.pages, binding, statement, source_sha256=capture.source.sha256)
        aggregate = corroborated_aggregate(capture.pdf.pages, binding, statement, capture.content, capture.source.sha256)
    except DocumentError as error:
        case["composition_extraction"] = {"outcome": error.outcome, "reason": str(error)}
        return statement
    if components or aggregate:
        case["composition_extraction"] = {"outcome": "EXTRACTED", "count": len(components + aggregate)}
    return replace(statement, measurements=statement.measurements + components + aggregate)


def _comparability(decoded: tuple[ResourceStatement, ...]) -> str:
    if any(cell.conflict for statement in decoded for cell in statement.measurements):
        return "MIXED"
    if any(cell.evidence_issue for statement in decoded for cell in statement.measurements):
        return "INSUFFICIENT_EVIDENCE"
    return "COMPATIBLE"


def _reconcile_cerium(decoded, binding, capture, case):
    from .cerium_reconciliation import verify_cerium_statement

    review = binding["cerium_reconciliation"]
    try:
        return tuple(verify_cerium_statement(capture.pdf, review, item, TOTAL_REO_15) for item in decoded)
    except DocumentError as error:
        case["chemical_reconciliation"] = {"outcome": error.outcome, "reason": str(error)}
        field = "conflict" if error.outcome == "SCIENTIFIC_CONFLICT" else "evidence_issue"
        return tuple(replace(item, measurements=tuple(
            replace(cell, **{field: str(error)}) if cell.variable in {"grade", "contained_treo_kt"} else cell
            for cell in item.measurements
        )) for item in decoded)


def _bind_declared_cutoff(statement, binding, document):
    cutoff = binding.get("cutoff", {})
    if statement.reported_cutoff_evidence or statement.cutoff_analyte not in NON_TREO_CUTOFF_ANALYTES:
        return statement
    if ((cutoff.get("value"), cutoff.get("unit"), cutoff.get("analyte"))
            != (statement.cutoff, statement.cutoff_unit, statement.cutoff_analyte)):
        return statement
    witnesses = tuple(
        located_statement_quote(document, page, quote)
        for page, quote in statement.context if reported_cutoff_matches(cutoff, (quote,))
    )
    if not witnesses or None in witnesses:
        return statement
    evidence = {"amount": cutoff["value"], "unit": cutoff["unit"], "analyte": cutoff["analyte"],
                "reported": cutoff["reported"], "source_sha256": document.source_sha256, "witnesses": witnesses}
    return replace(statement, reported_cutoff_evidence=evidence)


def _apply_reviewed_purpose(statement, binding, capture, original_cases):
    review = binding.get("reaffirmed_estimate")
    if review is not None:
        original = original_cases.get(review["original_case_id"], ())
        statement = reaffirmed_estimate(
            capture.pdf, review, statement, original[0] if len(original) == 1 else None, capture.source.publication_date,
            estimate_publication_policy=binding.get("estimate_publication_policy"),
        )
    if review := binding.get("reported_base_cutoff"):
        cutoff = binding["cutoff"]
        if cutoff_identity(statement) != (Decimal(cutoff["value"]), cutoff["unit"], cutoff["analyte"]):
            raise DocumentError("EVIDENCE_INSUFFICIENT", "REPORTED_BASE_CUTOFF_DOES_NOT_BIND_NATIVE_ROW")
        proof = reported_primary_cutoff(capture.pdf, review, scope=statement.scope, cutoff=cutoff)
        statement = replace(statement, reported_base_cutoff_evidence=proof,
                            research_flags=tuple(sorted({*statement.research_flags, PRIMARY_REPORTED_CUTOFF})))
    return statement


def _review_native_purposes(decoded, binding, capture, case, original_cases):
    try:
        review = tuple(_apply_reviewed_purpose(item, binding, capture, original_cases) for item in decoded)
    except DocumentError as error:
        case["reviewed_resource_purpose"] = {"status": error.outcome, "reason": str(error)}
        field = "conflict" if error.outcome == "SCIENTIFIC_CONFLICT" else "evidence_issue"
        return tuple(replace(statement, measurements=tuple(replace(cell, **{field: str(error)})
                                                           for cell in statement.measurements)) for statement in decoded)
    case["reviewed_resource_purpose"] = {"status": "VERIFIED_ORIGINAL_EVIDENCE"}
    return review


def bind_context(
    binding: dict, project: Entity, capture: CapturedSource, case: dict, *, cutoff: str, rules_sha: str,
    method_decisions: bool = False, extended_methods: bool = False, original_cases=None, classified_oxide: bool = False,
) -> list[BoundStatement]:
    """Bind one source case and record failures without invalidating independent cases."""
    source = capture.source
    execution_binding = binding
    if binding.get("precision_source_edition_sha256") not in {source.sha256, None}:
        execution_binding = {key: value for key, value in binding.items() if key != "precision_source_edition_sha256"}
    if extended_methods:
        execution_binding = {**execution_binding, "extended_methods": True}
    try:
        decoded = STRATEGIES[binding["strategy"]](capture.pdf.pages, execution_binding, source.publication_date)
    except DocumentError as error:
        describe_document_error(case, error)
        return []
    if binding["strategy"] == NATIVE_STRATEGY and (image_review := binding.get("treo_image_context")):
        decoded = tuple(_review_image(item, image_review, capture, case) for item in decoded)
    if binding.get("composition_table") or binding.get("oxide_aggregate_review"):
        decoded = tuple(_bind_composition(item, execution_binding, capture, case) for item in decoded)
    if binding.get("cerium_reconciliation"):
        decoded = _reconcile_cerium(decoded, binding, capture, case)
    if method_decisions:
        decoded = tuple(_bind_declared_cutoff(item, binding, capture.pdf) for item in decoded)
    if extended_methods and {"reported_base_cutoff", "reaffirmed_estimate"} & binding.keys():
        decoded = _review_native_purposes(decoded, binding, capture, case, original_cases or {})
    if "precision_source_edition_sha256" in execution_binding:
        events = {}
        for item in decoded:
            for cell in item.measurements:
                if proof := (cell.evidence_context or {}).get(PRINTED_PRECISION_EVIDENCE):
                    events[digest(proof)] = proof
        case[PRINTED_PRECISION_EVIDENCE] = list(events.values())
    if classified_oxide:
        from .classified_oxide_mass import selected_operand_evidence

        decoded = tuple(selected_operand_evidence(item, project.entity_id, capture.pdf,
                                                  binding.get("source_capture_sha256")) for item in decoded)
    bound = [
        _bound_statement(item, project, source, binding, capture.proofs, cutoff, rules_sha, capture.reacquired_at)
        for item in decoded
    ]
    case.update(
        outcome="EXTRACTED", reason="DECLARED_RESOURCE_STATEMENTS_BOUND",
        scientific_comparability=_comparability(decoded),
        scope_ids=[item.scope.scope_id for item in bound],
        observation_decisions=[item.decision.to_dict() for item in bound],
        observation_ids=[cell.raw.observation_id for item in bound for cell in item.measurements],
    )
    return bound
