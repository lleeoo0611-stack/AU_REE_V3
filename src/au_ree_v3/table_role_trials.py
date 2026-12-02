"""Replay table-model suggestions through existing exact-source and Census checks."""

from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from .census_composition_formulas import REGISTRY_V2_SHA256
from .census_metadata import load_projection_policy
from .contracts import canonical_json
from .documents import DocumentCache, DocumentError
from .fresh_observations import bind_source_plan
from .research_delta import ResearchBuild
from .resource_policy import RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256, supports_inferred_resource
from .resource_selection import propose_selections
from .resource_sources import ResourceSourceReader, plan_source_editions
from .resource_statement_qualifiers import bind_statement_qualifiers
from .resource_table_binding import bind_page_row, is_numbered_table_caption, normalize_table_label, original_line_span
from .source_inventory import CheckedSourceBody, verify_source_edition
from .sources import ContentStore, IntegrityError
from .table_role_model import propose

FROZEN_FOCUS = {"ENGINEERING_TABLE_BINDING": 47, "ENGINEERING_OCR": 46}
_DIRECT = {
    "ore_mt": ({"ore_mt"}, "TONNAGE"),
    "treo_grade_pct": ({"grade"}, "GRADE"),
    "contained_treo_kt": ({"contained_treo_kt"}, "CONTENT"),
    "magnet_oxide_kt": ({"mreo_ppm"}, "GRADE"),
}
_LINE = re.compile(r"(?:physical )?PDF page (\d+), line (\d+)(?:, columns (\d+)-(\d+))?", re.IGNORECASE)
_RESOURCE_ROW = {"RESOURCE", "TOTAL"}


def _target(column):
    default = (set(), None)
    if column in _DIRECT:
        return _DIRECT[column]
    if re.fullmatch(r"[a-z]+\d*o\d+_kt", column):
        return {column.removesuffix("_kt") + "_ppm"}, "GRADE"
    return default


def _matches_role(column, candidate, proposed):
    if candidate["task"] == "ROW":
        return proposed in _RESOURCE_ROW
    _, role = _target(column)
    return role is not None and proposed == role


def _line_number(field, page):
    if type(field) is int and field > 0:
        return field
    match = _LINE.search(field) if isinstance(field, str) else None
    return int(match[2]) if match and int(match[1]) == page else None


def _unique_line(lines, quote, *, before=None):
    if not isinstance(quote, str) or not quote.strip():
        return None
    normalized = normalize_table_label(quote)
    matching = [index for index, line in enumerate(lines[:before], 1) if normalize_table_label(line) == normalized]
    return matching[0] if len(matching) == 1 else None


def _position(lines, instance):
    page, proof = instance["physical_page"], instance["provenance"]
    row = next((line for field in ("row_line", "line_number", "line", "source_locator", "row_locator", "locator")
                if (line := _line_number(proof.get(field), page))), None)
    raw = next((proof[key] for key in ("row_quote", "printed_row", "line_text", "quote")
                if isinstance(proof.get(key), str) and proof[key].strip()), None)
    if raw is None and instance["task"] == "ROW":
        raw = instance["literal"]
    if row is None:
        row = _unique_line(lines, raw)
    if not row or row > len(lines) or raw and normalize_table_label(lines[row - 1]) != normalize_table_label(raw):
        return None
    caption = next((line for field in ("caption_line", "caption_locator")
                    if (line := _line_number(proof.get(field), page))), None)
    if caption is None:
        caption = _unique_line(lines, instance.get("caption"), before=row - 1)
    if (not caption or not 1 <= caption < row or not is_numbered_table_caption(lines[caption - 1])):
        return None
    return row, caption


def _matches_cell(instance, native):
    if instance["task"] == "ROW":
        return True
    if normalize_table_label(instance["literal"]) != normalize_table_label(native.value.text):
        return False
    locator = instance["provenance"].get("source_locator", "")
    match = _LINE.fullmatch(locator) if isinstance(locator, str) else None
    if match and match[3] and match[4]:
        return (int(match[3]), int(match[4])) == (native.value.start_column, native.value.end_column)
    position = instance["provenance"].get("token_columns")
    return (not isinstance(position, dict)
            or (position.get("start"), position.get("end")) == (native.value.start_column, native.value.end_column))


def _formal_cell_matches(cell, instance, native):
    if cell["value_state"] != "PRESENT" or cell["evidence_state"] != "FORMAL_DIRECT":
        return False
    values = (instance["source_sha256"], str(native.value.physical_page), native.value.text, native.unit, native.value.locator)
    governed = tuple(cell[key] for key in ("source_sha256", "physical_page", "raw_value", "raw_unit", "locator"))
    return values[:-1] == governed[:-1] and (values[-1] == governed[-1] or governed[-1].startswith(values[-1] + ";"))


class RasterGateReceipts:
    """Read the frozen OCR arithmetic gate receipts for exact same-source regions."""

    def __init__(self, directory, manifest_sha256):
        self.by_region = defaultdict(dict)
        self.pages = set()
        self.receipt_sha256 = None
        if directory is None:
            return
        root = Path(directory)
        receipt_bytes = (root / "stage_audit_receipt.json").read_bytes()
        receipt = json.loads(receipt_bytes)
        variants, rows = [(root / name).read_bytes() for name in ("variant_inputs.json.gz", "arithmetic_rows.json.gz")]
        if (receipt["source_manifest_sha256"] != manifest_sha256 or sha256(rows).hexdigest() != receipt["rows_sha256"]
                or sha256(variants).hexdigest() != receipt["variants_sha256"]):
            raise ValueError("Table role raster gates require the exact same frozen source and verified OCR receipts")
        self.receipt_sha256 = sha256(receipt_bytes).hexdigest()
        inputs = {row["region_id"]: (row["source_sha256"], row["physical_page"])
                  for row in json.loads(gzip.decompress(variants))}
        self.pages = set(inputs.values())
        self.by_region.update((identity, {}) for identity in inputs)
        for stage, observations in json.loads(gzip.decompress(rows)).items():
            for row in observations:
                identity = row["region_id"]
                if inputs.get(identity) != (row["source_sha256"], row["physical_page"]):
                    raise ValueError("An OCR arithmetic row is outside its frozen region input")
                counts = self.by_region[identity].setdefault(stage, {"rows": 0, "fully_passed": 0, "blockers": Counter()})
                conditions = list(row["arithmetic"].values())
                counts["rows"] += 1
                counts["fully_passed"] += bool(conditions) and all(check["status"] == "PASS" for check in conditions)
                for check in conditions:
                    if check["status"] == "PASS":
                        continue
                    missing = check.get("first_missing_operand") or {}
                    counts["blockers"][missing.get("reason", check["reason"])] += 1

    def for_cell(self, cell):
        exact, unmatched = [], []
        for digest, page, clip in cell.get("raster_regions", ()):
            identity = sha256(canonical_json([digest, page, list(map(float, clip))]).encode()).hexdigest()
            address = {"region_id": identity, "source_sha256": digest, "physical_page": page, "clip": clip}
            if identity in self.by_region:
                exact.append({**address, "stages": self.by_region[identity]})
            else:
                unmatched.append({**address, "same_source_page_in_stage_audit": (digest, page) in self.pages})
        return {"exact_same_regions": exact, "unmatched_regions": unmatched,
                "authoritative_raster_operand_available": any(
                    stage["fully_passed"] for region in exact for stage in region["stages"].values()
                )}


def _same_native_measurement(measurement, native):
    raw, evidence = measurement.raw, measurement.anchor
    locator = native.value.locator
    roles = (raw.variable, raw.raw_value, raw.raw_unit, evidence.page)
    return (roles == (native.variable, native.value.text, native.unit, native.value.physical_page)
            and (evidence.locator == locator or evidence.locator.startswith(locator + ";")))


class AuthorizedResourceTrials:
    """Re-evaluate eligible arrangements with the production, read-only source plan."""

    def __init__(self, bindings, manifest, source_sha, build, cas, cache):
        self.plan = None
        self.addresses = set()
        self.candidate_records = None
        self.cases_by_address = {}
        self.cache, self.cas, self.build = cache, cas, build
        if bindings is None:
            return
        body = Path(bindings).read_bytes()
        if sha256(body).hexdigest() != build.receipt["input_artifacts"]["bindings"]:
            raise ValueError("Independent resource trials require the exact authorized release binding file")
        self.plan = plan_source_editions(json.loads(body), manifest, source_sha)
        self.addresses = {(project.entity_id, edition["sha256"]) for _, edition, project in self.plan.matches}
        if self.plan.rules_sha != build.receipt["selection_rules_hash"]:
            raise ValueError("Independent resource trials require the exact authorized release rules")

    def _bound_records(self):
        if self.candidate_records is None:
            policy = self.build.receipt.get("r1_resource_selection_policy_sha256")
            method = policy in (RESOURCE_POLICY_V3_SHA256, RESOURCE_POLICY_V4_SHA256)
            extended = policy == RESOURCE_POLICY_V4_SHA256
            classified = self.build.receipt.get("census_composition_formula_registry_sha256") == REGISTRY_V2_SHA256
            reader = ResourceSourceReader(self.cas.root, self.plan, self.cache)
            source_cases, statements = bind_source_plan(self.plan, reader, method_decisions=method,
                                                        extended_methods=extended, classified_oxide=classified)
            proposal = propose_selections(statements, r1_v2=supports_inferred_resource(policy),
                                          method_decisions=method, extended_methods=extended)
            records, source_status = defaultdict(list), defaultdict(list)
            for statement in statements:
                key = statement.project.entity_id, statement.source.sha256
                records[key].extend((measurement, statement.case_id) for measurement in statement.measurements)
            for case in source_cases:
                source_status[case["project_id"], case.get("source_sha256")].append(case.get("outcome"))
            self.candidate_records, self.selected, self.cases_by_address = records, proposal.selected, source_status
        return self.candidate_records

    def assess(self, project, digest, column, original):
        address = project, digest
        if address not in self.addresses:
            return {"status": "NOT_RUN", "reason": "PROJECT_SCOPE_UNBOUND", "authorized_same_edition_binding": False}
        records = self._bound_records()
        matches = [(measurement, case) for measurement, case in records[address]
                   if _same_native_measurement(measurement, original)]
        if len(matches) != 1:
            reason = "EVIDENCE_UNBOUND" if not matches else "VALUE_CONFLICT"
            return {"status": "NOT_RUN", "reason": reason, "authorized_same_edition_binding": True,
                    "official_source_cases": self.cases_by_address[address]}
        measurement, case = matches[0]
        result = {"authorized_same_edition_binding": True, "case_id": case, "observation_id": measurement.raw.observation_id,
                  "resource_scope_id": measurement.raw.scope_id, "temporal_decision_id": measurement.validation.temporal_decision_id}
        if measurement.validation.outcome != "VALIDATED":
            return {**result, "status": "FAIL", "reason": "VALIDATION_INCOMPLETE",
                    "validation_detail": measurement.validation.reason}
        if self.selected.get(measurement.raw.observation_id) != measurement:
            return {**result, "status": "FAIL", "reason": "NO_APPROVED_SELECTION"}
        if column not in {"ore_mt", "treo_grade_pct", "contained_treo_kt"}:
            return {**result, "status": "NOT_RUN", "reason": "NO_APPROVED_SELECTION"}
        return {**result, "status": "PASS", "reason": "FORMAL_VALUE_SELECTED"}


class TableRoleTrials:
    """Probe existing release gates; experimental roles never create a selection."""

    def __init__(self, *, sources, cas, build, bindings=None, ocr_audit=None):
        self.build = ResearchBuild.load(Path(build))
        source_bytes = Path(sources).read_bytes()
        self.source_manifest_sha256 = sha256(source_bytes).hexdigest()
        manifest = json.loads(source_bytes)
        if (self.build.receipt["input_artifacts"]["sources"] != self.source_manifest_sha256
                or self.build.receipt["research_cutoff"] != manifest["cutoff"]):
            raise ValueError("Table role trials require the exact governed build and same source freeze")
        self.raster = RasterGateReceipts(ocr_audit, self.source_manifest_sha256)
        self.cutoff = manifest["cutoff"]
        self.timezone = ZoneInfo(manifest["timezone"])
        self.cas = ContentStore(Path(cas))
        self.cache = DocumentCache()
        self.admission = AuthorizedResourceTrials(bindings, manifest, self.source_manifest_sha256, self.build,
                                                  self.cas, self.cache)
        self.editions = defaultdict(list)
        for item in manifest["editions"]:
            if item["kind"] == "pdf":
                for project in item["project_ids"]:
                    self.editions[item["sha256"], project].append(item)
        projection = load_projection_policy(self.build.census_columns)
        self.columns = {row["column_id"]: row["display_name"] for row in projection.rows}
        self.documents = {}
        self.proof_checks = {}
        self.tables = {}

    def _document(self, digest, project, extent):
        address = digest, project
        if not self.editions[address]:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "SOURCE_VERSION_UNBOUND")
        if address not in self.proof_checks or digest not in self.documents:
            body = self.cas.read(digest)
            reader = CheckedSourceBody(self.cas, digest, body)
            if address not in self.proof_checks:
                proofs = tuple(verify_source_edition(edition, reader, self.cutoff, self.timezone)
                               for edition in self.editions[address])
                self.proof_checks[address] = [item for item in proofs if item["status"] == "ELIGIBLE"]
            if not self.proof_checks[address]:
                raise DocumentError("EVIDENCE_INSUFFICIENT", "SOURCE_CUTOFF_UNPROVEN")
            if digest not in self.documents:
                self.documents[digest] = self.cache.pdf(body, digest, last_page=extent)
        if not self.proof_checks[address]:
            raise DocumentError("EVIDENCE_INSUFFICIENT", "SOURCE_CUTOFF_UNPROVEN")
        return self.documents[digest], self.proof_checks[address]

    def _native_table(self, doc, lines, page, row, caption):
        address = doc.source_sha256, page, row, caption
        if address not in self.tables:
            bound = bind_page_row(doc, page=page, row_line=row, caption_line=caption)
            qualifiers = bind_statement_qualifiers(doc, (original_line_span(lines, caption, page),),
                                                  physical_page=page, row_line=row, row_text=lines[row - 1])
            self.tables[address] = bound, qualifiers
        return self.tables[address]

    def _probe(self, cell, instance, extents):
        digest, page, project = instance["source_sha256"], instance["physical_page"], cell["project_id"]
        result = {"source_sha256": digest, "physical_page": page}
        try:
            doc, decisions = self._document(digest, project, extents[digest])
            if not 1 <= page <= len(doc.pages):
                raise DocumentError("EVIDENCE_INSUFFICIENT", "LOCATION_UNBOUND")
            lines = doc.pages[page - 1].splitlines()
            result["source_temporal_decision_ids"] = sorted({decision["decision_id"] for decision in decisions})
            if (address := _position(lines, instance)) is None:
                raise DocumentError("EVIDENCE_INSUFFICIENT", "RESOURCE_STATEMENT_UNBOUND")
            row, caption = address
            result.update(row_line=row, caption_line=caption)
            bound, qualifiers = self._native_table(doc, lines, page, row, caption)
        except DocumentError as error:
            return {**result, "disposition": "BLOCKED", "blocked_reason": "EVIDENCE_UNBOUND",
                    "binding_detail": str(error)}
        except IntegrityError:
            return {**result, "disposition": "BLOCKED", "blocked_reason": "SOURCE_INTEGRITY_FAILED"}
        except OSError:
            return {**result, "disposition": "BLOCKED", "blocked_reason": "SOURCE_UNAVAILABLE"}
        result["qualifiers"] = {key: item["status"] for key, item in qualifiers["roles"].items()}
        variables, _ = _target(cell["column_id"])
        options = [field for field in bound if field.variable in variables and _matches_cell(instance, field)]
        result["reproduced_native_variables"] = sorted({field.variable for field in options})
        if len(options) != 1:
            return {**result, "disposition": "BLOCKED", "blocked_reason": "FIELD_BINDING_UNBOUND"}
        original = options[0]
        result["native_numeric_locator"] = original.value.locator
        result["native_unit"] = original.unit
        result["native_species"] = original.chemical_basis
        result["printed_interval"] = original.raw_rounding_interval
        governed = self.build.census[project, self.columns[cell["column_id"]]]
        result["existing_formal_witness"] = _formal_cell_matches(governed, instance, original)
        result["independent_admission"] = admission = self.admission.assess(project, digest, cell["column_id"], original)
        if admission["status"] == "PASS":
            return {**result, "disposition": "PASS", "original_observation_id": admission["observation_id"]}
        return {**result, "disposition": admission["status"], "blocked_reason": admission["reason"]}

    def _compare_cell(self, model, cell, extents, predictions):
        summaries = {method: {"suggestions": 0, "passed": False, "native_fields_reproduced": 0,
                              "independently_admitted_or_rejected": False} for method in ("rule", "model")}
        candidates, verified = [], {}
        for item in cell["candidates"]:
            if item["project_id"] != cell["project_id"]:
                raise ValueError("Table role downstream candidate belongs to a different Project")
            identity = item["instance_id"]
            if identity not in predictions:
                predictions[identity] = propose(model, item)
            suggested = predictions[identity]
            calls = {"rule": item.get("lexical_baseline"), "model": suggested["role"] if suggested else None}
            interested = [name for name, role in calls.items() if _matches_role(cell["column_id"], item, role)]
            disposition = None
            if interested:
                if identity not in verified:
                    verified[identity] = self._probe(cell, item, extents)
                disposition = verified[identity]
                for method in interested:
                    summary = summaries[method]
                    summary["suggestions"] += 1
                    summary["passed"] |= disposition["disposition"] == "PASS"
                    summary["independently_admitted_or_rejected"] |= (
                        disposition.get("independent_admission", {}).get("status") in {"PASS", "FAIL"})
                    summary["native_fields_reproduced"] += bool(disposition.get("reproduced_native_variables"))
            candidates.append({"instance_id": item["instance_id"], "rule_role": calls["rule"], "prediction": suggested,
                               "existing_gate_replay": disposition})
        return {"cell_id": cell["cell_id"], "focus": cell.get("focus", cell.get("replay_cause")),
                "baseline": cell["baseline"], "methods": summaries, "candidate_checks": candidates,
                "ocr_gate_replay": self.raster.for_cell(cell)}

    def __call__(self, model, cells):
        groups = Counter(cell.get("focus", cell.get("replay_cause")) for cell in cells)
        if groups != FROZEN_FOCUS or len({row["cell_id"] for row in cells}) != sum(FROZEN_FOCUS.values()):
            raise ValueError("Table role downstream experiment requires all 93 frozen recovery keys")
        extents = defaultdict(int)
        for row in cells:
            for item in row["candidates"]:
                digest = item["source_sha256"]
                extents[digest] = max(extents[digest], item["physical_page"])
        predictions = {}
        audits = [self._compare_cell(model, cell, extents, predictions) for cell in sorted(cells, key=lambda row: row["cell_id"])]
        totals = _summarize_trials(audits)
        totals.update({
            "fixed_keys": groups, "governed_build_sha256": self.build.receipt_sha,
            "source_manifest_sha256": self.source_manifest_sha256, "ocr_stage_receipt_sha256": self.raster.receipt_sha256,
            "distinct_pdfs_read": len(self.documents), "source_project_edition_checks": len(self.proof_checks),
            "existing_science_gates_executed": all(
                data["independently_admitted_or_rejected"] for data in totals["methods"].values()
            ),
            "candidate_gate_scope": "Exact edition and locators, source qualifiers, independent authorized binding and production selection",
            "unbound_conditions_hold_without_writes": True,
            "new_selections_written": 0,
        })
        return totals, audits


def _summarize_trials(audits):
    methods = {method: Counter() for method in ("rule", "model")}
    reasons, strata, admission_statuses = Counter(), defaultdict(Counter), Counter()
    for row in audits:
        focus = row["focus"]
        for method, stats in row["methods"].items():
            for key in ("passed", "suggestions", "native_fields_reproduced", "independently_admitted_or_rejected"):
                methods[method][key] += stats[key]
                strata[focus][f"{method}_{key}"] += stats[key]
            if stats["suggestions"]:
                methods[method]["keys_with_suggestions"] += 1
        for candidate in row["candidate_checks"]:
            trial = candidate["existing_gate_replay"]
            if trial and trial["disposition"] != "PASS":
                reasons[trial["blocked_reason"]] += 1
            if trial and (assessment := trial.get("independent_admission")):
                admission_statuses[assessment["status"]] += 1
    return {
        **{method + "_passed": counts["passed"] if counts["independently_admitted_or_rejected"] else None
           for method, counts in methods.items()},
        "independent_admission_attempts": admission_statuses,
        "keys_without_locator_evidence": sum(not row["candidate_checks"] for row in audits),
        "keys_with_exact_ocr_region": sum(bool(row["ocr_gate_replay"]["exact_same_regions"]) for row in audits),
        "keys_with_exact_ocr_region_arithmetic": sum(any(region["stages"] for region in row["ocr_gate_replay"]["exact_same_regions"])
                                                     for row in audits),
        "keys_with_qualified_raster_operand": sum(row["ocr_gate_replay"]["authoritative_raster_operand_available"] for row in audits),
        "methods": methods, "by_focus": dict(strata), "candidate_gate_blockers": reasons,
    }
