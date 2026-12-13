"""Attribute resource evidence to the printed estimate, never to a PDF page alone."""

import re
import unicodedata

from .census_field_binding import registered_subject_conflict
from .issuer_status import index_scope_aliases
from .researcher_resource_rules import cutoff_receipt, scope_receipt


_TABLE = re.compile(r"\btable\s+([a-z]?\d+[a-z]?(?:[.\-][a-z0-9]+)*|[a-z])\b", re.I)
_FILLER = frozenset("a an the of is at reported mineral resource resources estimate cut off grade".split())
_HEADING = re.compile(
    r"^[A-Z][\w'’-]*(?: [A-Z][\w'’-]*){0,6} (?:Project|Deposit)"
    r"(?:[, –-]+(?:[A-Z][\w-]* ){0,2}[A-Z][\w-]*)?[:.]?$"
)
_FOREIGN = re.compile(
    r"\b(?:tonnes?|mt)\s+(?:of\s+)?(?:copper|gold|iron(?: ore)?|cobalt|HM|heavy mineral)\b|"
    r"%\s*(?:iron|copper|cobalt|HM)\b|\b(?:copper[- ]gold[- ]cobalt|iron ore deposit)\b", re.I)
_RARE = re.compile(r"\b(?:TREO|REO|REEs?|rare earths?|NdPr|monazite|xenotime|niobium|Nb2O5)\b", re.I)


def _plain(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub("[–—−]", "-", text).split())


def _subject(text, aliases):
    return next((a for a in aliases if re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", text)), "")


def _signature(text, subject):
    # Preserve analytes, numeric precision, alternative thresholds and every scope qualifier.
    residual = text.replace(subject, "", 1).replace("cut-off", "cut off")
    return [t for t in re.findall(r"\d+(?:\.\d+)?|[^\W_]+|[%<>≤≥+/-]", residual) if t not in _FILLER]


def _match(anchor, title, subject):
    # Table 2.1 and 2.10 are different statements even when printed side by side.
    labels = _TABLE.findall(anchor)
    if labels != _TABLE.findall(title) or len(labels) > 1:
        return ""
    if anchor and anchor == title and subject:
        return "literal_caption"
    if labels or not subject or not re.search(r"\b(?:mineral resources?|mre)\b", title):
        return ""
    # An unnumbered selected global estimate can be paraphrased on the same page.
    # Require the same project, estimate date, and reported threshold including basis.
    if not (re.search(r"\b(?:19|20)\d\d\b", title) and re.search(r"\d\s*(?:ppm|%)", title)):
        return ""
    if _signature(re.sub(r"\bglobal\b", "", anchor), subject) == _signature(title, subject):
        return "dated_threshold"
    return ""


def estimate_link(table, anchors, project):
    """Provide reproducible positive evidence or an explicit failed match per table."""
    title = _plain(table["title"])
    aliases = [_plain(a) for a in index_scope_aliases(project)]
    if anchors:
        # Only a preselected statement can corroborate a shortened commodity suffix.
        for alias in tuple(aliases):
            shortened = re.split(r"\s+(?:heavy )?rare earths?\b", alias, maxsplit=1)[0]
            if len(shortened) >= 5 and shortened not in aliases:
                aliases.append(shortened)
    alias = _subject(title, aliases)
    total = scope_receipt([{"quote": table["title"]}])
    proof = {"subject": alias, "labels": _TABLE.findall(title), "match": "", "whole_project": total}
    if not anchors:
        if total and alias:
            proof["match"] = "named_total"
        return proof
    for item in anchors:
        witness = item["evidence"]
        if (witness.get("sha256"), witness.get("page")) != (table["sha256"], table["page"]):
            continue
        scope = _plain(item["value"])
        if match := _match(scope, title, alias if alias and _subject(scope, [alias]) else ""):
            threshold = cutoff_receipt([{"quote": item["value"]}])
            if threshold and table.get("cutoff") and any(
                    threshold[key] != table["cutoff"].get(key) for key in ("value", "cutoff_basis")):
                continue
            return proof | {"match": match, "anchor": item["value"], "page": witness["page"],
                            "sha256": witness["sha256"]}
    return proof


def competing_section(lines, index, project, registry, names):
    """Resolve a registered peer's own section even when the cover names many projects."""
    start = max(0, index - 18)
    for position in range(index - 1, start - 1, -1):
        header = lines[position]
        if names.search(header):
            return ""
        if _HEADING.fullmatch(header):
            if registered_subject_conflict(header, "", "", project, registry):
                return header
            return ""
    return ""


def foreign_measurement(quote, window):
    """Only exclude a positive non-REE assay or tonnage in the statement context."""
    return bool(_FOREIGN.search(quote) and not _RARE.search(window))


def foreign_table(title, page):
    """Locate unique caption and its own printed metal and unit bands, stopping before the next table."""
    text = " ".join(page.split())
    if not title or text.count(title) != 1:
        return ""
    section = _TABLE.split(text.partition(title)[2], maxsplit=1)[0][:340]
    if _RARE.search(title + " " + section):
        return ""
    if (re.search(r"\b(?:copper|gold|cobalt|iron|zinc|nickel)\b", section, re.I)
            and re.search(r"\(g/t\)|\(%\)", section, re.I)
            and re.search(r"\b(?:classification|category)\b", section, re.I)):
        return title + section
    return ""
