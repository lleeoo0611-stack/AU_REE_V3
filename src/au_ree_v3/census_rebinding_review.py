"""Locate unpublished-for-display resource evidence without assigning numerical cells."""

from collections import defaultdict
import re

from .census_display_evidence import display_temporal, source_anchor
from .issuer_status import index_scope_aliases
from .researcher_resource_rules import (
    CUTOFF, DATES, LABEL, RESTATEMENT, SCOPE, cutoff_receipt, date_receipt, restatement_receipt, scope_receipt,
)
from .resource_statement_text import is_mineral_resource_statement

_MRE_CONTEXT = re.compile(r"\b(?:(?:mineral\s+)?resource\s+(?:estimate|statement|summary)|MRE|JORC)\b", re.I)
_CONTAINED = re.compile(r"\b(?:contained.{0,45}TREO|TREO\s*\((?:t|kt|tonnes)\))(?!\w)", re.I)
_CATEGORY = {"mi_treo_kt": re.compile(r"\b(?:Measured\s*(?:&|and|\+)\s*Indicated|Indicated)\b", re.I),
             "inf_treo_kt": re.compile(r"\bInferred\b", re.I)}
_DEPOSIT_PANEL = re.compile(r"\b(?P<name>[A-Z][\w'-]*(?: [A-Z][\w'-]*){0,4})\s+"
                            r"[Dd]eposit\s*(?:[:–—-]\s*)?(?:JORC|Mineral Resource|Resource Estimate)\b")
_MAX_LOCATIONS = 8
_REVIEW_LINE = re.compile(r"resource|\bmre\b|jorc|cut[- ]?off|treo|deposit|project\s+total", re.I)


def _review_window(lines, index):
    return " ".join(line for line in lines[max(0, index - 5):index + 7] if line)


def _known_names(project):
    names = list(index_scope_aliases(project))
    if " — " not in project.name:
        names.extend(re.sub(r"\s+(?:rare earths?|critical minerals?|mineral sands?)?\s*project$", "", name, flags=re.I)
                     for name in tuple(names))
    terms = "|".join(re.escape(name) for name in names if len(name) > 3)
    return re.compile(r"(?<!\w)(?:" + terms + r")(?!\w)" if terms else r"(?!)", re.I)


def _partial_attempt(rule, record, reason, witness=None):
    return {
        "required": [rule], "passed": {rule: witness} if witness else {},
        "evidence": {key: record[key] for key in ("page", "sha256", "quote", "locator", "published_at")}
        | {"read_method": ["text_layer"]},
        "value": None, "first_blocking_reason": reason, "review_only": True,
    }


def _page_attempts(edition, page, text, cover, name, public, needed, cutoff):
    lines = [" ".join(raw.split()) for raw in text.splitlines()]
    for index, line in enumerate(lines):
        if not _REVIEW_LINE.search(line):
            continue
        context = _review_window(lines, index)
        if not name.search(context) or not _MRE_CONTEXT.search(context):
            continue
        locator = f"PDF page {page}, line {index + 1}"
        proof = source_anchor(edition, page=page, quote=line, locator=locator,
                              published_at=public.publication_date or "" if public else "",
                              temporal_decision_id=public.decision_id if public else "")
        witness = {"physical_page": page, "locator": locator, "quote": line, "source_sha256": edition["sha256"]}
        if "mre_scope" in needed and (scope := scope_receipt([witness])):
            bound = name.search(line) and is_mineral_resource_statement(line)
            yield "mre_scope", _partial_attempt(SCOPE, proof, "PROJECT_SCOPE_UNBOUND", scope if bound else None)
        if "mre_date" in needed and name.search(line) and is_mineral_resource_statement(line):
            _, reason = date_receipt(proof, {}, [witness], cutoff)
            # A text hit is not a validated MRE. Qualify the date only on an admitted table in the main binder.
            yield "mre_date", _partial_attempt(DATES, proof, reason or "PROJECT_SCOPE_UNBOUND")
            if restatement_receipt(cover, [witness], proof, None):
                yield "mre_date", _partial_attempt(RESTATEMENT, proof, "SOURCE_RESTATES_ESTIMATE")
        if "mre_cutoff" in needed and (threshold := cutoff_receipt([witness])):
            yield "mre_cutoff", _partial_attempt(CUTOFF, proof, "PROJECT_SCOPE_UNBOUND", threshold if name.search(line) else None)
        if _CONTAINED.search(line):
            for field, category in _CATEGORY.items():
                if field in needed and category.search(context):
                    yield field, _partial_attempt(LABEL, proof, "COLUMN_ROLE")
        if "mre_scope" in needed and (deposit := _DEPOSIT_PANEL.search(line)):
            yield "deposit", (deposit["name"], witness)


def scan_project_originals(project, cohort, assets, editions, temporal, survey, cutoff):
    """Collect named leads from exact PDF bytes for rules whose rows do not bind."""
    needed = {field for field, (status, *_rest) in cohort.items() if status != "PRESENT"}
    if not (needed & ({"mre_cutoff", "mre_date", "mre_scope"} | _CATEGORY.keys())):
        return {}, {}, {}
    name = _known_names(project)
    located, deposits, read = defaultdict(list), defaultdict(list), {}
    for sha in sorted(assets | editions.keys()):
        edition = editions.get(sha) or next((item for item in survey.editions[sha]
                                               if project.project_id in item["project_ids"]), None)
        if edition is None or edition["kind"] != "pdf" or not (pages := survey.pages(sha)):
            continue
        publication = display_temporal(temporal, edition)
        read[sha] = {"pages": len(pages), "nonempty_native_pages": sum(bool(page.strip()) for page in pages)}
        for number, text in enumerate(pages, 1):
            if not _MRE_CONTEXT.search(text) or not name.search(" ".join(text.split())):
                continue
            for field, record in _page_attempts(edition, number, text, pages[0], name, publication, needed, cutoff):
                if field == "deposit":
                    deposit, location = record
                    if location not in deposits[deposit]:
                        deposits[deposit].append(location)
                elif len(located[field]) < _MAX_LOCATIONS and record not in located[field]:
                    located[field].append(record)
    return dict(located), dict(deposits), read
