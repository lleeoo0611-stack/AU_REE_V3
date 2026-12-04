"""Verify exact exchange listing editions without inferring an absent issuer's status."""

import csv
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

from .contracts import ContractViolation, canonical_json
from .contracts.temporal import TemporalEvidence, evaluate_temporal
from .issuer_publication import archive_index_url, parse_archive_index
from .registry import SHA256
from .sources import validate_capture_proof
from .study_freeze import read_acquisition_freeze


APPROVED_CONTENT_PROOF = "APPROVED_PUBLISHER_CONTENT_SHA"
ASX_DIRECTORY = "https://www.asx.com.au/asx/research/ASXListedCompanies.csv"
_DATE_HEADING = re.compile(
    r"ASX listed companies as at (?P<date>[A-Z][a-z]{2} [A-Z][a-z]{2} +\d{1,2} \d{2}:\d{2}:\d{2}) "
    r"(?P<offset>AE[SD]T) (?P<year>\d{4})"
)
_COLUMNS = ("Company name", "ASX code", "GICS industry group")
_LISTED_CODE = re.compile(r"[A-Z0-9]{3,6}")


def asx_directory_date(heading):
    """Decode the native exchange clock, checking the explicit AEST/AEDT label."""
    matched = _DATE_HEADING.fullmatch(heading)
    if not matched:
        raise ContractViolation("ASX directory has no exact publisher date heading")
    try:
        instant = datetime.strptime(f'{matched["date"]} {matched["year"]}', "%a %b %d %H:%M:%S %Y")
    except ValueError as error:
        raise ContractViolation("ASX directory publisher date is invalid") from error
    instant = instant.replace(tzinfo=ZoneInfo("Australia/Sydney"))
    if instant.tzname() != matched["offset"] or instant.strftime("%a") != heading.split()[5]:
        raise ContractViolation("ASX directory publisher clock disagrees with its calendar and timezone")
    return instant


def canonical_issuer_name(value):
    """Normalize typography and Limited/Ltd while preserving the rest of the legal identity."""
    if not isinstance(value, str) or not value.strip():
        return ""
    text = unicodedata.normalize("NFKC", value).casefold()
    text = re.sub(r"\blimited\b", "ltd", text)
    return " ".join(word for word in re.split(r"[\s,.]+", text) if word)


def same_registered_issuer(legal_name, registered_name):
    """Match a legal name to its registry spelling that can omit the Limited suffix."""
    published = canonical_issuer_name(legal_name).removesuffix(" ltd")
    registered = canonical_issuer_name(registered_name).removesuffix(" ltd")
    return bool(published and published == registered)


def _company_rows(text):
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    rows = iter(reader)
    first = next(rows, [])
    if len(first) != 1:
        raise ContractViolation("ASX directory requires its native publication date line")
    heading = first[0]
    header = next((row for row in rows if row), None)
    if tuple(header or ()) != _COLUMNS:
        raise ContractViolation("ASX directory does not have the publisher's listed-entity column contract")
    lines, entries = text.splitlines(), {}
    for row in rows:
        if not row:
            continue
        if (len(row) != len(_COLUMNS) or not _LISTED_CODE.fullmatch(row[1])
                or not canonical_issuer_name(row[0]) or row[1] in entries):
            raise ContractViolation("ASX directory contains an invalid or ambiguous issuer row")
        entries[row[1]] = {"legal_name": row[0], "csv_row": reader.line_num, "quote": lines[reader.line_num - 1]}
    if not entries:
        raise ContractViolation("ASX listing directory has no entity rows")
    return heading, entries


@dataclass(frozen=True)
class ASXDirectory:
    edition: dict
    rows: dict[str, dict]

    def status(self, code, issuer=None):
        if self.edition.get("temporal_decision", {}).get("status") != "ELIGIBLE":
            return "EXACT_EXCHANGE_DIRECTORY_AFTER_RESEARCH_CUTOFF"
        if not code:
            return "NO_EXCHANGE_CODE_LEAD"
        row = self.rows.get(code)
        if row is None:
            return "EXACT_CUTOFF_DIRECTORY_HAS_NO_CODE_DELISTING_NEEDS_AFFIRMATIVE_EVIDENCE"
        if not canonical_issuer_name(issuer):
            return "EXACT_CUTOFF_DIRECTORY_MATCH_NEEDS_PROJECT_ISSUER_LINK"
        if canonical_issuer_name(row["legal_name"]) != canonical_issuer_name(issuer):
            return "EXCHANGE_CODE_ENTITY_DIFFERS_FROM_VERIFIED_PROJECT_ISSUER"
        return "EXACT_CUTOFF_EXCHANGE_DIRECTORY_MATCH"

    def find(self, code, issuer):
        """Return native record evidence for an independently linked legal entity and code."""
        if self.status(code, issuer) != "EXACT_CUTOFF_EXCHANGE_DIRECTORY_MATCH":
            return None
        return {**self.edition, "ticker": code, **self.rows[code]}


def exchange_listing_pins(holder_path):
    """Read the immutable official exchange dependency for either authorized evidence route."""
    if not holder_path:
        return None
    pin = json.loads(holder_path.read_bytes()).get("exchange_directory")
    if pin is None:
        return None
    if pin.get("evidence_mode") == APPROVED_CONTENT_PROOF:
        hashes = {"source_sha256", "lost_receipt_sha256", "acquisition_ledger_sha256"}
        fields = hashes | {"edition_date", "evidence_mode"}
    else:
        hashes = {"source_sha256", "receipt_sha256"}
        fields = hashes | {"edition_date"}
    if (set(pin) != fields or any(not isinstance(pin[key], str) or not SHA256.fullmatch(pin[key]) for key in hashes)
            or len({pin[key] for key in hashes}) != len(hashes)):
        raise ContractViolation("Exchange directory requires a complete exact source and evidence pin")
    return pin


def _content_pin_ledger(pin, settings):
    freeze = read_acquisition_freeze(settings)
    if not freeze or freeze["sha256"] != pin["acquisition_ledger_sha256"]:
        raise ContractViolation("Content-only exchange proof requires the exact acquisition ledger")
    recorded = [r for r in freeze["requests"] if r.get("label") == "ASX_LISTED_COMPANIES"
                and r.get("sha256") == pin["source_sha256"] and r.get("receipt_sha256") == pin["lost_receipt_sha256"]
                and r.get("url") == ASX_DIRECTORY and r.get("kind") == "csv"
                and r.get("status") == "PUBLIC_CAPTURED" and r.get("http_status") == 200]
    if len(recorded) != 1:
        raise ContractViolation("Content-only exchange proof lacks a unique historical source entry")
    return recorded[0]


def _directory_clock(pin, settings, content):
    sha = pin["source_sha256"]
    if pin.get("evidence_mode") == APPROVED_CONTENT_PROOF:
        record = _content_pin_ledger(pin, settings)
        return record["completed_at"], record["bytes"], (), {
            "source_capture_sha256": None, "source_evidence_mode": APPROVED_CONTENT_PROOF,
            "lost_receipt_sha256": pin["lost_receipt_sha256"],
            "acquisition_ledger_sha256": pin["acquisition_ledger_sha256"],
        }
    capture = pin["receipt_sha256"]
    proof = validate_capture_proof(content, capture, sha, settings.timezone)
    receipt = json.loads(content.read(capture))
    if (receipt["requested_url"] != ASX_DIRECTORY or receipt["final_url"] != ASX_DIRECTORY
            or receipt["kind"] != "csv"):
        raise ContractViolation("ASX directory capture is not the official listed companies CSV")
    return receipt["acquired_at"], receipt["bytes"], (proof,), {"source_capture_sha256": capture}


def directory_reference_matches(reference):
    """Validate the public evidence fields without conflating a lost receipt with a verified one."""
    source, capture = reference.get("source_sha256"), reference.get("source_capture_sha256")
    if not isinstance(source, str) or not SHA256.fullmatch(source):
        return False
    if reference.get("source_evidence_mode") != APPROVED_CONTENT_PROOF:
        return isinstance(capture, str) and bool(SHA256.fullmatch(capture)) and capture != source
    hashes = [reference.get(key) for key in ("lost_receipt_sha256", "acquisition_ledger_sha256")]
    return (capture is None and all(isinstance(s, str) and SHA256.fullmatch(s) for s in hashes)
            and len({source, *hashes}) == 3)


def load_asx_directory(holder_path, settings, content):
    """Check official bytes, native publisher clock and governing research cutoff."""
    pin = exchange_listing_pins(holder_path)
    if pin is None:
        return None
    source = pin["source_sha256"]
    clock, byte_count, evidence, reference = _directory_clock(pin, settings, content)
    raw = content.read(source)
    if len(raw) != byte_count:
        raise ContractViolation("Exchange directory length conflicts with its fixed acquisition record")
    try:
        heading, rows = _company_rows(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, csv.Error) as error:
        raise ContractViolation("ASX directory could not be read as exact native CSV") from error
    native = asx_directory_date(heading)
    publisher_day = native.astimezone(settings.timezone).date().isoformat()
    cutoff = settings.research_cutoff.isoformat()
    if publisher_day != pin["edition_date"] or native > datetime.fromisoformat(clock):
        raise ContractViolation("ASX directory date conflicts with the fixed edition or collection freeze")
    publisher_proof = TemporalEvidence(source, "PUBLISHER_EDITION_RECORD", publisher_day,
                                       f"sha256:{source}#row:1", source)
    decision = evaluate_temporal(source_sha256=source, cutoff=cutoff, effective_date=publisher_day,
                                 acquired_at=clock, evidence=(*evidence, publisher_proof))
    return ASXDirectory(
        {"exchange": "ASX", "edition_date": publisher_day, "edition_timestamp": native.isoformat(),
         "date_heading": heading, "source_url": ASX_DIRECTORY, "source_sha256": source,
         **reference, "temporal_decision": json.loads(canonical_json(decision.to_dict()))},
        rows,
    )


def asx_removal_pins(document):
    """Validate the shape of official exchange lifecycle evidence pins."""
    configured = document.get("exchange_removals", ())
    checked = {}
    for pin in configured:
        if (set(pin) != {"code", "archive_day", "document_id", "archive_sha256", "capture_sha256"}
                or not _LISTED_CODE.fullmatch(pin["code"])
                or not re.fullmatch(r"\d{8}", pin["document_id"])
                or any(not SHA256.fullmatch(pin[key]) for key in ("archive_sha256", "capture_sha256"))
                or pin["archive_sha256"] == pin["capture_sha256"] or pin["code"] in checked):
            raise ContractViolation("Exchange removal evidence must bind a unique exact code and native archive")
        checked[pin["code"]] = pin
    return checked


def review_asx_removals(document, settings, content):
    """Read affirmative exchange removal records, separately from current directory absence."""
    result = {}
    cutoff = settings.research_cutoff.isoformat()
    for code, pin in asx_removal_pins(document).items():
        digest, capture = pin["archive_sha256"], pin["capture_sha256"]
        validate_capture_proof(content, capture, digest, settings.timezone)
        receipt = json.loads(content.read(capture))
        year = int(pin["archive_day"][:4])
        endpoint = archive_index_url(code, year)
        if receipt["requested_url"] != endpoint or receipt["final_url"] != endpoint or receipt["kind"] != "html":
            raise ContractViolation("ASX removal capture does not bind the exact code and calendar year")
        matches = [row for row in parse_archive_index(content.read(digest), code, year)
                   if row["document_id"] == pin["document_id"]]
        if (len(matches) != 1 or matches[0]["archive_day"] != pin["archive_day"]
                or matches[0]["headline"].strip().casefold() != "removal from official list"):
            raise ContractViolation("ASX code removal is not explicitly recorded in the publisher index")
        if pin["archive_day"] <= cutoff:
            result[code] = {**pin, "exchange": "ASX", "source_url": endpoint,
                            "headline": matches[0]["headline"], "status": "DELISTED",
                            "proof_scope": "OFFICIAL_EXCHANGE_CODE_REMOVAL"}
    return result
