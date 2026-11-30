"""Replay combined R84B alternatives against frozen V3 originals without writes to research."""

import argparse
from collections import Counter, defaultdict
import csv
import gzip
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from au_ree_v3.comparability import TOTAL_REO_15
from au_ree_v3.contracts import canonical_json
from au_ree_v3.contracts.temporal import evaluate_temporal
from au_ree_v3.development import review_development_language
from au_ree_v3.documents import DocumentCache, DocumentError
from au_ree_v3.forecast import review_production_forecasts
from au_ree_v3.fresh_research import verify_source_manifest
from au_ree_v3.issuer_publication import (
    PUBLICATION_SCHEMA, is_dated_asx_pdf, verify_publisher_edition,
)
from au_ree_v3.project_attributes import review_attributes
from au_ree_v3.registry import load_profile, load_registry
from au_ree_v3.resource_selection import primary_treo_cutoff_issue
from au_ree_v3.resource_statement_qualifiers import bind_statement_qualifiers, reported_cutoff_values
from au_ree_v3.resource_statement_text import flatten_report_text, reported_treo_species
from au_ree_v3.resource_table_binding import bind_page_row, is_numbered_table_caption, original_line_span
from au_ree_v3.sources import ContentStore, validate_edition_proofs

ROWS = {"ore_mt": "ore_mt", "treo_grade_pct": "grade", "contained_treo_kt": "contained_treo_kt"}

DATE = "restatement_date_as_estimate"
CUT = "choose_ambiguous_cutoff"
CHEMISTRY = "assume_same_cerium_species"
THRESHOLD = "unsupported_native_threshold"
SCOPE = "inherit_related_scope"
STAGE = "historical_stage_label"
GEOLOGY = "historical_geology_mapping"
ISSUER = "historic_issuer_attribution"
FORECAST = "different_product_output"
GROUPS = {
    "ALL_NINE": frozenset({DATE, CUT, CHEMISTRY, THRESHOLD, SCOPE, STAGE, GEOLOGY, ISSUER, FORECAST}),
    "RESOURCE_FOUR": frozenset({DATE, CUT, CHEMISTRY, THRESHOLD}),
    "RESOURCE_SCOPE": frozenset({DATE, CUT, CHEMISTRY, THRESHOLD, SCOPE}),
    "RELATED_TEXT_CONTEXT": frozenset({SCOPE, STAGE, GEOLOGY, ISSUER}),
    "FORECAST_SCOPE": frozenset({FORECAST, SCOPE}),
}
RESTATES = re.compile(r"\b(?:previously reported|remains? unchanged|first reported|no changes to|re-?stat(?:es|ed))\b", re.I)
CERIUM = re.compile(r"\bCe(?:2O3|O2)\b", re.I)
NATIVE_NUMBER = re.compile(r"(?<![A-Za-z0-9])[+-]?[0-9]+(?:[.,][0-9]+)*(?![A-Za-z0-9])")
ORIGINAL_REASON = "NO_APPROVED_SELECTION"


def shas(data):
    return sha256(data).hexdigest()


def scope_rows(decisions, rows):
    """Read the fixed direct and dependent populations and both original witness summaries."""
    scopes, dependents = {}, set()
    for item in decisions["decisions"]:
        judgment = item["judgment_id"]
        option = item["options"][1]
        covered = {
            entry["cell"]: entry for name in
            ("complete_remaining_gate_cases", "remaining_gate_cases_not_fully_replayed")
            for entry in option[name]
        }
        if set(covered) != set(item["direct_keys"]):
            raise ValueError("R84B option claims differ from its exact direct targets")
        for key, evidence in covered.items():
            if key in scopes:
                raise ValueError("R84B grouping repeats a direct key")
            scopes[key] = (judgment, rows[key], evidence)
        dependents.update(item["dependent_keys"])
    if (len(scopes) != decisions["direct_rejected_cells"]
            or len(dependents) != decisions["distinct_linked_dependent_cells"]
            or {group for group, _, _ in scopes.values()} != GROUPS["ALL_NINE"]):
        raise ValueError("R84B combined scenario population differs from its frozen decision list")
    return scopes, dependents


def source_spans(row, checked):
    examples = list(json.loads(row["readback"])) + checked.get("original_witnesses", [])
    return [item for item in examples if item.get("quote") and item.get("physical_page")]


class FrozenReplay:
    """Run the existing source and native scientific checks against one local CAS."""

    def __init__(self, cas, source_path, profile, manifest_sha, scopes, forecast_bindings, release_id):
        self.cas = ContentStore(cas)
        raw = self.cas.read(manifest_sha)
        if raw != source_path.read_bytes():
            raise ValueError("Joint replay inputs require the frozen manifest")
        self.sources = json.loads(raw)
        self.settings = load_profile(profile)
        registry = load_registry(self.settings.registry_path)
        self.registry = {p.project_id: p for p in registry.projects}
        self.timezone = ZoneInfo(self.sources["timezone"])
        self.cutoff = self.sources["cutoff"]
        integrity = verify_source_manifest(self.settings, self.sources, registry, self.cas)
        if integrity["failures"]:
            raise ValueError("Frozen manifest did not verify")
        confirmed = set(integrity["verified_capture_sha256"])
        self.editions = defaultdict(list)
        self.by_capture = {}
        self.extents = defaultdict(int)
        for item in self.sources["editions"]:
            if item["receipt_sha256"] in confirmed:
                self.editions[item["sha256"]].append(item)
                self.by_capture[item["receipt_sha256"]] = item
        for _, row, checked in scopes.values():
            for mark in source_spans(row, checked):
                sha, page = mark["source_sha256"], mark["physical_page"]
                self.extents[sha] = max(self.extents[sha], page)
        self.cache = DocumentCache()
        self.attribute_cells, attributes = review_attributes(
            self.settings, registry, self.sources, manifest_sha, integrity, cas, release_id,
        )
        self.issuers = {row["project_id"]: row for row in attributes["issuer_current_attributes"]
                        if row["column_id"] == "unlisted_company"}
        self.attribute_checks = defaultdict(list)
        for row in attributes["cases"]:
            self.attribute_checks[row["project_id"]].append({
                key: row[key] for key in ("case_id", "source_sha256", "attribute_kind", "verdict", "reason") if key in row
            })
        with TemporaryDirectory() as scratch:
            self.forecasts = review_production_forecasts(profile, source_path, cas, forecast_bindings, Path(scratch) / "forecast.json")
        self._source_pages = set()

    @lru_cache
    def document(self, sha):
        if not self.editions[sha] or self.editions[sha][0]["kind"] != "pdf":
            return None
        try:
            return self.cache.pdf(self.cas.read(sha), sha, self.extents[sha])
        except DocumentError:
            return None

    @lru_cache
    def temporal(self, capture, *, hypothetical_restatement=False, effective=None):
        source = self.by_capture[capture]
        proofs = validate_edition_proofs(self.cas, source, self.timezone)
        day = source.get("publication_date")
        if hypothetical_restatement and is_dated_asx_pdf(source["url"]):
            record = {"schema": PUBLICATION_SCHEMA, "kind": "ASX_DATED_EDITION_PATH",
                      "source_sha256": source["sha256"], "capture_sha256": capture}
            try:
                extra = verify_publisher_edition(record, receipt=json.loads(self.cas.read(capture)),
                                                  edition=source, timezone=self.timezone,
                                                  reference_sha=shas((canonical_json(record) + "\n").encode()))
            except ValueError:
                extra = None
            if extra and not any(p.evidence_id == extra.evidence_id for p in proofs):
                proofs = (*proofs, extra)
        if hypothetical_restatement:
            auth_days = sorted(proof.public_on for proof in proofs if proof.kind == "PUBLISHER_EDITION_RECORD")
            if auth_days and day in (None, auth_days[0]):
                day = auth_days[0]
        bound = day if hypothetical_restatement and day is not None and effective is None else None
        return evaluate_temporal(
            source_sha256=source["sha256"], cutoff=self.cutoff, publication_date=day,
            acquired_at=source["acquired_at"], reacquired_at=source["reacquired_at"],
            observation_role="HISTORICAL_MEASUREMENT" if hypothetical_restatement or effective else "DOCUMENT",
            effective_date=effective, historical_date_upper_bound=bound, evidence=proofs,
        )

    def read_case(self, row, checked):
        observations, valid = {}, {}
        for mark in source_spans(row, checked):
            sha, page = mark["source_sha256"], mark["physical_page"]
            doc = self.document(sha)
            if doc is None or not 1 <= page <= len(doc.pages):
                continue
            self._source_pages.add((sha, page))
            lines, quote = doc.pages[page - 1].splitlines(), flatten_report_text(mark["quote"])
            if quote not in flatten_report_text(" ".join(lines)):
                continue
            for edition in self.editions[sha]:
                decision = self.temporal(edition["receipt_sha256"])
                if decision.status != "ELIGIBLE":
                    continue
                key = (sha, page, quote)
                observations.setdefault(key, {"source_sha256": sha, "physical_page": page, "quote": quote})
                if row["project_id"] in edition["project_ids"]:
                    valid.setdefault(key, edition)
        return observations, valid

    @lru_cache
    def native_table(self, sha, page, line):
        doc = self.document(sha)
        content = doc.pages[page - 1].splitlines()
        captions = [index for index, text in enumerate(content[:line - 1], 1) if is_numbered_table_caption(text)]
        if not captions:
            return (), {}
        index = captions[-1]
        try:
            bindings = bind_page_row(doc, page=page, row_line=line, caption_line=index)
            caption = original_line_span(content, index, page)
            report = bind_statement_qualifiers(doc, (caption,), physical_page=page, row_line=line, row_text=content[line-1])
        except DocumentError:
            return (), {}
        return tuple(bindings or ()), report["roles"]

    def scoped_restatement(self, project, quote):
        where = re.search(r"\bresource\b", quote, re.I)
        if not where or not RESTATES.search(quote):
            return False
        name = self.registry[project].name.split("—", 1)[0].strip()
        aliases = [name, *re.findall(r"\(([^)]+)\)", name)]
        return any(re.search(rf"\b{re.escape(alias)}\b", quote, re.I) for alias in aliases)

    def resource_checks(self, row, checked, evidence, valid, active):
        dates, chemistry, cutoffs, positions, qualifiers = [], [], [], [], []
        target = ROWS[row["column_id"]]
        for sha, page, quote in evidence:
            if (sha, page, quote) not in valid:
                continue
            for line, native in enumerate(self.document(sha).pages[page - 1].splitlines(), 1):
                printed = flatten_report_text(native)
                if len(NATIVE_NUMBER.findall(printed)) < 2 or printed not in quote:
                    continue
                cells, roles = self.native_table(sha, page, line)
                for cell in cells:
                    if cell.variable == target and cell.value is not None and cell.header is not None:
                        positions.append({"source_sha256": sha, "unit": cell.unit, "token": cell.value.to_dict(),
                                          "header": cell.header.to_dict(), "chemical_basis": cell.chemical_basis})
                        qualifiers.append(roles)
            chemistry.extend(reported_treo_species((quote,)))
            cutoffs.extend(reported_cutoff_values(quote))
            edition = valid[sha, page, quote]
            if DATE in active and self.scoped_restatement(row["project_id"], quote):
                dates.append(self.temporal(edition["receipt_sha256"], hypothetical_restatement=True).to_dict())
        downstream = checked.get("remaining_gate") or checked.get("downstream_gate")
        reason = checked.get("remaining_reason") or checked.get("downstream_diagnostic")
        typed = {"native_measurement_positions": positions, "bound_statement_qualifiers": [
            {name: evidence["status"] for name, evidence in item.items()} for item in qualifiers
        ], "native_cutoffs": cutoffs, "printed_treo_members": sorted(set(chemistry))}
        if dates:
            typed["same_scope_restatement_trials"] = dates
        result = resource_remaining_gate(row, evidence, active, downstream, reason, typed)
        return {**result, "resource_checks": typed}

    def nonresource_checks(self, group, row, checked, evidence, active):
        project, column = row["project_id"], row["column_id"]
        verdict = checked.get("executed_check", {})
        remaining = checked.get("remaining_reason") or checked.get("downstream_diagnostic")
        selected = self.attribute_cells.get((project, column))
        scoped_sources = {sha for sha, _, _ in evidence}
        if (selected and selected.get("source_sha256") in scoped_sources
                and selected.get("value") == row["v2_value"]):
            return {"status": "VERIFIED_UNLOCK", "reason": None, "unlocked": True,
                    "checks": {"route": "review_attributes", "source_sha256": selected["source_sha256"]}}
        if column == "unlisted_company":
            actual = self.issuers.get(project, {})
            native = {"route": "review_issuer_status", "status": actual.get("status"), "reason": actual.get("reason")}
            return hold(remaining or "PROJECT_SCOPE_UNBOUND", native, decisive=bool(actual))
        if column.startswith("forecast_"):
            cases = [case for case in self.forecasts["cases"]
                     if (case.get("project_id") or (case.get("raw_observation") or {}).get("project_id")) == project]
            native = {"route": "review_production_forecasts", "bound_cases": len(cases),
                      "formal": any(case.get("formal_selection") for case in cases)}
            return hold(remaining or ORIGINAL_REASON, native, decisive=bool(cases) and not native["formal"])
        if column.startswith("development_stage"):
            native = {"route": "review_attributes + review_development_language",
                      "current_scoped_checks": self.attribute_checks[project],
                      "original_roles": [list(item) for _, _, quote in evidence for item in review_development_language(quote)]}
            if group == SCOPE and STAGE in active:
                native["joint_scope_requires_dated_event"] = True
            return hold(remaining or ORIGINAL_REASON, native)
        native = {"route": "review_attributes",
                  "current_scoped_checks": self.attribute_checks[project],
                  "recorded_qualification": verdict.get("outcome"),
                  "matching_exact_native_quotes": len(evidence)}
        return hold(remaining or ORIGINAL_REASON, native)


def hold(reason, checks=None, *, decisive=False):
    return {"status": "DECISIVE_NO_UNLOCK" if decisive else "REMAINING_GATE",
            "reason": reason, "checks": checks or {}, "unlocked": False}


def resource_remaining_gate(row, evidence, active, downstream, reason, typed):
    """Apply only literal, relevant combined alternatives when evaluating each unchanged gate."""
    trials = typed.get("same_scope_restatement_trials", ())
    dated = DATE in active and any(item["status"] == "ELIGIBLE" and item.get("historical_date_upper_bound")
                                   for item in trials)
    typed["joint_option_applicability"] = {
        "restatement_verified_requested_scope": dated,
        "cerium_literal_conflict": CHEMISTRY in active and
        {"ce2o3", "ceo2"} <= {x.casefold() for _, _, line in evidence for x in CERIUM.findall(line)},
        "approved_or_experimental_threshold_positions": [
            item for item in typed["native_cutoffs"]
            if item["analyte"] is not None and (
                primary_treo_cutoff_issue(item["analyte"], item["unit"], item["amount"].replace(",", ""),
                                          r1_v2=True, alternative_cutoff=True) is None
                or (THRESHOLD in active and item["analyte"].upper() == "TVHM")
            )
        ],
    }
    if downstream == "EFFECTIVE_DATE" and dated:
        reason = ("CHEMICAL_BASIS_UNBOUND" if set(typed["printed_treo_members"]) != set(TOTAL_REO_15)
                  else ORIGINAL_REASON)
    if reason == "UNSUPPORTED_CUTOFF_BASIS" and THRESHOLD in active and not typed["joint_option_applicability"][
        "approved_or_experimental_threshold_positions"
    ]:
        return hold(reason, {"threshold_hypothesis_does_not_cover_this_native_analyte": True}, decisive=True)
    return hold(reason or ORIGINAL_REASON)


def dependent_gate(identifier, rows, evaluated):
    project, _ = identifier.split(":", 1)
    inputs = [f"{project}:{column}" for column in json.loads(rows[identifier]["upstream_cells"])]
    frontier = [key for key in inputs if not evaluated.get(key, {}).get("unlocked")
                and rows.get(key, {}).get("result") != "ACCEPT_UNDER_CURRENT_RULES"]
    return {"status": "UPSTREAM_REJECTED" if frontier else "REMAINING_GATE", "blocking_inputs": frontier,
            "verified_inputs": len(inputs) - len(frontier), "unlocked": False}


def run_scenarios(reader, scopes, dependencies, rows, by_group):
    results = {}
    for name, active in GROUPS.items():
        reduced = {}
        for key, (group, row, checked) in scopes.items():
            if group not in active:
                continue
            witnesses, scoped = reader.read_case(row, checked)
            if row["v3_state_r83"] == "PRESENT":
                verdict = hold(None, {"baseline_state": "PRESENT"}, decisive=True)
            elif not scoped:
                verdict = hold("PROJECT_SCOPE_UNBOUND", decisive=False)
            elif row["column_id"] in ROWS:
                verdict = reader.resource_checks(row, checked, witnesses, scoped, active)
            else:
                verdict = reader.nonresource_checks(group, row, checked, witnesses, active)
            reduced[key] = {
                **verdict, "judgment": group, "exact_scope_witnesses": len(scoped), "statement_witnesses": len(witnesses),
                "native_source_sha256": sorted({sha for sha, _, _ in scoped}),
                "witnesses": list(witnesses.values())[:3],
            }
        linked = set().union(*(by_group[group] for group in active)) & dependencies
        propagated = {key: dependent_gate(key, rows, reduced) for key in sorted(linked)}
        results[name] = {
            "options": sorted(active), "direct_executed": len(reduced), "direct_outcomes": dict(Counter(r["status"] for r in reduced.values())),
            "dependents_executed": len(propagated), "dependent_outcomes": dict(Counter(r["status"] for r in propagated.values())),
            "verified_unlocked_cells": sum(r["unlocked"] for r in (*reduced.values(), *propagated.values())),
            "cases": reduced, "dependent_cases": propagated,
        }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--research", type=Path, default=Path("docs/research"))
    for name in ("sources", "cas", "profile", "forecast-bindings", "out"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    args = parser.parse_args()
    ledger = args.research / "v2_replay_r84_v1.csv.gz"
    decision_path = args.research / "v2_replay_decision_list_r84_v1.json"
    decision = json.loads(decision_path.read_bytes())
    ledger_sha = shas(ledger.read_bytes())
    if ledger_sha != decision["input_fingerprints"]["diagnostic_csv_gz"]:
        raise ValueError("Joint replay ledger differs from the fixed R84B population")
    with gzip.open(ledger, "rt", encoding="utf-8") as handle:
        rows = {f"{row['project_id']}:{row['column_id']}": row for row in csv.DictReader(handle)}
    direct, linked = scope_rows(decision, rows)
    manifest_sha = decision["input_fingerprints"]["r83_source_manifest"]
    replay = FrozenReplay(args.cas, args.sources, args.profile, manifest_sha, direct, args.forecast_bindings, decision["release_id"])
    by_group = {item["judgment_id"]: set(item["dependent_keys"]) for item in decision["decisions"]}
    result = {
        "schema": "v2-joint-policy-replay-v1", "cutoff": replay.cutoff, "release_id": decision["release_id"],
        "decision_list_sha256": shas(decision_path.read_bytes()), "r84b_ledger_sha256": ledger_sha,
        "source_manifest_sha256": manifest_sha, "policy_enacted": False, "formal_outputs_modified": False,
        "scenarios": run_scenarios(replay, direct, linked, rows, by_group),
        "source_pages_examined": len(replay._source_pages),
    }
    args.out.write_text(canonical_json(result) + "\n", encoding="utf-8")
    print(json.dumps({name: {key: group[key] for key in ("direct_executed", "dependents_executed", "verified_unlocked_cells")}
                      for name, group in result["scenarios"].items()}, sort_keys=True))


if __name__ == "__main__":
    main()
