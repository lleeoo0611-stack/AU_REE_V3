"""Rebind exact native resource rows to their qualified Census display facts."""

from dataclasses import dataclass
import re

from .development import calendar_precedes
from .documents import DocumentError
from .native_table_discovery import discover_page_rows
from .observations import NUMBER, digest, exact_value
from .registry import PROJECT_ID, SHA256
from .resource_statement_qualifiers import bind_statement_qualifiers, qualifier_display_context

SCHEMA = "resource-statement-review-v1"
_TOTAL = re.compile(r"^(?:Grand |Global |Combined )?Total\b", re.I)
_NUMBER = re.compile(rf"(?<![\w.]){NUMBER}(?![\w.])")
_LOCATOR = re.compile(r"PDF page (\d+)")
_FIELDS = {
    "CUTOFF": "resource_cutoff_as_reported",
    "ESTIMATE_EFFECTIVE_DATE": "resource_estimate_effective_date",
}
_SHADOW_KEYS = {
    "CUTOFF": ("reported_cutoff", "reported_cutoff_locator"),
    "ESTIMATE_EFFECTIVE_DATE": ("estimate_effective_date", "estimate_date_locator", "estimate_date_token",
                                "estimate_effective_date_locator"),
}


def _plain(text):
    return " ".join(text.split())


@dataclass(frozen=True, slots=True)
class RowAddress:
    page: int
    caption: str
    label: str

    @classmethod
    def load(cls, raw):
        page, caption, label = raw["page"], _plain(raw["caption"]), _plain(raw["row_label"])
        if type(page) is not int or page < 1 or not caption or not _TOTAL.match(label):
            raise ValueError("A companion address must identify a printed resource total")
        return cls(page, caption, label)


@dataclass(frozen=True, slots=True)
class Companion:
    project_id: str
    source_sha256: str
    scope_name: str
    primary: RowAddress
    secondary: RowAddress
    reference: dict


def _companions(spec):
    links = {}
    for raw in spec["companion_tables"]:
        primary, secondary = (RowAddress.load(raw[side]) for side in ("primary", "secondary"))
        project, source, name = raw["project_id"], raw["source_sha256"], _plain(raw["scope_name"])
        reference = raw["reference"]
        key = project, source, primary
        if (not PROJECT_ID.fullmatch(project) or not SHA256.fullmatch(source) or not name
                or primary.page == secondary.page or key in links
                or reference["physical_page"] != secondary.page or reference["role"] != "CUTOFF"
                or any(name.casefold() not in addr.caption.casefold() for addr in (primary, secondary))):
            raise ValueError("Companion tables must uniquely identify the same named scope and source")
        links[key] = Companion(project, source, name, primary, secondary, reference)
    return links


def _row_address(document, row, caption):
    original = document.locate(row.physical_page, line=row.row_line).text
    label = re.split(r"\s{2,}", original.strip(), maxsplit=1)[0]
    return RowAddress(row.physical_page, _plain(" ".join(anchor.text for anchor in caption)), _plain(label))


def _quantity_signature(row):
    return tuple((cell.variable, cell.unit, cell.chemical_basis) for cell in row.cells)


def _same_printed_total(primary, secondary):
    if len(primary.cells) != len(secondary.cells):
        return False
    left, right = _quantity_signature(primary), _quantity_signature(secondary)
    common_roles = {a[0] for a, b in zip(left, right, strict=True) if a == b and a[0] is not None}
    incompatible = any(a[0] and b[0] and a != b for a, b in zip(left, right, strict=True))
    return (not incompatible and "grade" in common_roles and len(common_roles) >= 3
            and all(exact_value(a.value.text) == exact_value(b.value.text)
                    for a, b in zip(primary.cells, secondary.cells, strict=True)))


def _companion_qualifier(document, primary, link):
    matches = []
    for row in discover_page_rows(document, page=link.secondary.page):
        if row.cells and _row_address(document, row, row.cells[0].caption) == link.secondary:
            matches.append(row)
    if len(matches) != 1 or not _same_printed_total(primary, matches[0]):
        raise ValueError("Companion resource total did not replay uniquely with matching typed quantities")
    secondary, = matches
    report = bind_statement_qualifiers(
        document, secondary.cells[0].caption, physical_page=secondary.physical_page,
        row_line=secondary.row_line, row_text=document.locate(secondary.physical_page, line=secondary.row_line).text,
        reviewed=(link.reference,),
    )
    cutoff = report["roles"]["CUTOFF"]
    if cutoff["status"] != "BOUND":
        raise ValueError("Companion resource cutoff did not replay with its cited table")
    # Keep both corroborating totals and the separate qualifier quotation.
    return {
        **cutoff, "via": {
            "kind": "SAME_EDITION_REPEAT_OF_PRINTED_TOTAL",
            "primary_row": primary.row_locator, "secondary_row": secondary.row_locator,
            "secondary_table": secondary.cells[0].caption[0].locator,
        },
    }


def _combine_cutoff(report, linked):
    local = report["roles"]["CUTOFF"]
    if local["status"] == "CONFLICT" or (local["status"] == "BOUND" and local["value"] != linked["value"]):
        return {
            "status": "CONFLICT", "value": None, "reason": "COMPANION_AND_LOCAL_CUTOFF_DIFFER",
            "witnesses": [*local["witnesses"], *linked["witnesses"]],
        }
    return linked if local["status"] != "BOUND" else local


def _numbers(text):
    return tuple(exact_value(match[0]) for match in _NUMBER.finditer(text))


def _native_qualifiers(document, caption, row, row_text):
    try:
        return bind_statement_qualifiers(
            document, caption, physical_page=row.physical_page, row_line=row.row_line, row_text=row_text,
        )
    except DocumentError as error:
        return {"status": "BLOCKED", "reason": str(error), "roles": {}}


class ResourceStatementReview:
    """Connect already verified original cells to independently replayed qualifiers."""

    def __init__(self, spec, manifest_sha):
        if spec.get("schema") != SCHEMA or spec.get("source_manifest_sha256") != manifest_sha:
            raise ValueError("Resource statement review differs from the verified source manifest")
        self.database_sha = spec["historical_sqlite_sha256"]
        if not SHA256.fullmatch(self.database_sha):
            raise ValueError("Resource statement review requires a pinned candidate snapshot")
        self.companions = _companions(spec)
        self.visited = set()
        self.rows = {}
        self.positions = {}
        self._reviews = {}

    def verify_cohort(self, database_sha):
        if self.database_sha != database_sha:
            raise ValueError("Resource statement review differs from the pinned candidate snapshot")

    def bind(self, cell, edition, scope, document, row, caption, context):
        address = _row_address(document, row, caption)
        project, source = cell["project_id"], document.source_sha256
        statement_id = digest([SCHEMA, project, source, row.row_locator, [part.locator for part in caption]])
        row_text = document.locate(row.physical_page, line=row.row_line).text
        if statement_id not in self.rows:
            report = _native_qualifiers(document, caption, row, row_text)
            key = project, source, address
            if link := self.companions.get(key):
                if scope is None or report.get("status") == "BLOCKED":
                    raise ValueError("Companion resource requires a registry-bound primary scope and table")
                report["roles"]["CUTOFF"] = _combine_cutoff(report, _companion_qualifier(document, row, link))
                self.visited.add(key)
            self.rows[statement_id] = {
                "project_id": project, "source_sha256": source, "scope": scope.text if scope else None,
                "physical_page": row.physical_page, "row_locator": row.row_locator, "row_label": address.label,
                "row_text": row_text, "caption": address.caption, "qualifiers": report, "context": context,
            }
            if scope is not None:
                self._add_reviews(statement_id, cell, edition, scope, report)
        self.positions[cell["candidate_id"]] = {
            "statement_id": statement_id, "variable": cell["variable"], "native_unit": cell["native_unit"],
            "chemical_basis": cell["chemical_basis"], "value_anchor": cell["value_anchor"],
            "header_anchor": cell["header_anchor"], "unit_anchor": cell["unit_anchor"],
        }
        return self._context(statement_id, context) if scope is not None else context

    def _context(self, identity, original):
        report = self.rows[identity]["qualifiers"]
        context = {**original, **qualifier_display_context(report), "resource_relationship_id": identity}
        for role, fields in _SHADOW_KEYS.items():
            if report["roles"].get(role, {}).get("status") == "CONFLICT":
                for key in fields:
                    context.pop(key, None)
        linked = report["roles"].get("CUTOFF", {}).get("via")
        if linked:
            context["reported_cutoff_companion_row"] = linked["secondary_row"]
        return context

    def enrich_geometry(self, record):
        """Attach qualifiers to a geometry value only when its original total replays."""
        text = record["row_anchor"]["text"]
        values = _numbers(text)
        if len(values) < 3 or not _TOTAL.match(text.strip()):
            return record
        captions = {_plain(anchor["text"]) for anchor in record["caption_anchors"]}
        matching = [key for key, row in self.rows.items()
                    if row["scope"] and row["project_id"] == record["project_id"]
                    and row["source_sha256"] == record["source_sha256"] and row["physical_page"] == record["physical_page"]
                    and row["caption"] in captions and _TOTAL.match(row["row_label"])
                    and _numbers(row["row_text"]) == values]
        if len(matching) != 1:
            return record
        return {**record, "display_context": self._context(matching[0], record["display_context"])}

    def _add_reviews(self, identity, cell, edition, scope, report):
        publication = edition["publication_date"] or ""
        decision = edition["temporal_decision"]
        first_public = decision["earliest_proven_public_date"]
        proven_date = publication or first_public
        if not proven_date:
            return
        for role, field in _FIELDS.items():
            entry = report["roles"].get(role, {})
            if entry.get("status") != "BOUND":
                continue
            quantity = self._display_value(role, entry, proven_date)
            if quantity is None:
                continue
            value, token, unit = quantity
            witness = entry["witnesses"][0]
            locator = witness["locator"]
            page = _LOCATOR.match(locator)[1]
            context = {
                "display_rule": "as-reported-resource-review-v1", "recovery_rule": SCHEMA,
                "publication_date_status": "AS_REPORTED" if publication else "UNKNOWN_CONTEXT",
                "first_proven_public_date": first_public,
                "physical_page": page, "temporal_decision_id": decision["decision_id"],
                "qualifier_link": witness["link_kind"], "resource_relationship_id": identity,
                "qualifier_field": field, "raw_token": token,
            }
            if unit:
                context["raw_unit"] = unit
            if via := entry.get("via"):
                context.update(qualifier_link=via["kind"], primary_resource_row=via["primary_row"],
                               corroborating_resource_row=via["secondary_row"])
            identifier = digest([identity, role, locator])
            context["candidate_id"] = identifier
            self._reviews[identifier] = {
                "project_id": cell["project_id"], "data_role": "REPORTED_RESOURCE", "state": "CANDIDATE",
                "label": value, "reason": "ORIGINAL_STATEMENT_QUALIFIER_DISPLAY_ONLY",
                "source_sha256": edition["sha256"], "source_capture_sha256": edition["receipt_sha256"],
                "source_url": edition["url"], "publication_date": publication, "locator": locator,
                "quote": witness["quote"], "scope": scope.text, "context": context,
            }

    @staticmethod
    def _display_value(role, entry, proven_date):
        item = entry["value"]
        if role == "CUTOFF":
            return qualifier_display_context({"roles": {role: entry}})["reported_cutoff"], item["amount"], item["unit"]
        date = item["date"]
        if proven_date.startswith(date) or calendar_precedes(date, proven_date):
            return date, item.get("as_reported", date), ""
        return None

    @property
    def reviews(self):
        return tuple(self._reviews[key] for key in sorted(self._reviews))

    def receipt(self):
        if set(self.companions) != self.visited:
            raise ValueError("Some reviewed companion tables did not match the exact original cohort")
        return {"schema": SCHEMA, "database_sha256": self.database_sha,
                "positions": self.positions, "rows": self.rows,
                "qualifier_review_ids": sorted(self._reviews)}
