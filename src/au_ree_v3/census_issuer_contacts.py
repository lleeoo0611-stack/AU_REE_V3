"""Bind website references printed in an issuer's own dated contact material."""

import re
from urllib.parse import urlsplit

from .census_display_evidence import source_anchor
from .census_metadata import public_source_url
from .exchange_listing import canonical_issuer_name

_LINK = re.compile(
    r"(?<![@./\w-])(?:(?:https?://)|(?:www\.))?(?:[a-z0-9-]+\.)+(?:com(?:\.au)?|net(?:\.au)?|org(?:\.au)?|au|co\.uk|limited)"
    r"(?=[/:,;.)\]\s]|$)", re.I,
)
_DIRECTORY = re.compile(r"\b(?:corporate directory|corporate information|company directory)\b", re.I)
_OWN_SECTION = re.compile(r"^(?:registered office|principal (?:place of business|office)|stock exchange listing)\b", re.I)
_EXTERNAL_SECTION = re.compile(r"^(?:share regist(?:er|ry)|auditors?|solicitors?)\b", re.I)
_WEBSITE_LABEL = re.compile(r"^website\s*:?[\s]*$", re.I)
_CONTACT_TRAIL = re.compile(r"(?:^|\|)\s*(?:w|web(?:site)?)\s*:?\s*$", re.I)


def _literal_identity(developer):
    issuer = canonical_issuer_name(developer).removesuffix(" ltd").removesuffix(" nl").removesuffix(" plc")
    if len(issuer) >= 3:
        literal = r"[\s,]+".join(map(re.escape, issuer.split()))
        return re.compile(rf"(?<![\w.]){literal}(?![\w.]|-[a-z0-9])", re.I)


def _corporate_directory(lines, index, marker):
    prefix = lines[:index]
    if not _WEBSITE_LABEL.fullmatch(lines[index][:marker].strip()) or not any(_DIRECTORY.search(l) for l in prefix[:12]):
        return
    section = next((line for line in reversed(prefix) if _OWN_SECTION.search(line) or _EXTERNAL_SECTION.search(line)), "")
    if _OWN_SECTION.search(section):
        return section


def _labelled_site(lines, index, marker, identity, ticker, issuer_quote):
    prefix = lines[index][:marker].strip()
    if section := _corporate_directory(lines, index, marker):
        return "ISSUER_DIRECTORY", section
    trailer = r"(?:[’']s)?\s+(?:corporate\s+)?website\s*(?:at|:)?\s*$"
    if any(re.fullmatch(trailer, prefix[m.end():], re.I) for m in identity.finditer(prefix)):
        return "NAMED_ISSUER_WEBSITE", prefix
    if ticker and f"({ticker})" in issuer_quote and re.search(rf"\b{re.escape(ticker)}{trailer}", prefix, re.I):
        return "NAMED_ISSUER_WEBSITE", prefix


def _contact_site(lines, index, match, hostname, marks_issuer, *, first_page=False):
    if not marks_issuer(hostname):
        return
    before = lines[index][:match.start()].strip()
    after = lines[index][match.end():].strip()
    if _CONTACT_TRAIL.search(before):
        return "ISSUER_CONTACT_MARKER", before
    if not before and not after and index < 10:
        return "ISSUER_COVER_DOMAIN", lines[index]
    if not before and not after and first_page and not any(lines[index + 1:]):
        return "ISSUER_COVER_FOOTER", lines[index]
    email_domain = hostname.removeprefix("www.")
    if not before and re.fullmatch(rf"(?:E:\s*)?[\w.+-]+@{re.escape(email_domain)}", after, re.I):
        return "ISSUER_CONTACT_DOMAIN", lines[index]
    if not after and re.search(r"\b(?:Australia\s+\d{4}|Australia)\s*$", before, re.I):
        return "ISSUER_ADDRESS_DOMAIN", before
    company_id = re.search(r"\bAustralia\s+ABN\s+\d{2}(?:\s+\d{3}){3}$", before, re.I)
    domain_mail = re.compile(rf"\b[\w.+-]+@{re.escape(email_domain)}(?:\s|$)", re.I)
    if first_page and company_id and not after and any(domain_mail.search(line) for line in lines[index+1:index+4]):
        return "ISSUER_ADDRESS_DOMAIN", before


def published_contact_websites(project, edition, survey, temporal, *, matches_issuer):
    """Keep the print location, legal-identity text and observed contact layout."""
    if not (identity := _literal_identity(project.developer)):
        return
    ticker = project.listing_code
    exchange = re.compile(rf"\bASX\s*:\s*{re.escape(ticker)}\b", re.I) if ticker else None
    for page, native in enumerate(survey.pages(edition["sha256"]), 1):
        lines = [" ".join(line.split()) for line in native.splitlines()]
        issuer_quote = next((line for line in lines if identity.search(line)), "")
        exchange_quote = next((line for line in lines[:10] if exchange and exchange.fullmatch(line)), "")
        if not (issuer_quote or exchange_quote):
            continue
        for index, line in enumerate(lines):
            for match in _LINK.finditer(line):
                ref = match[0]
                if not (url := public_source_url(ref if "://" in ref else f"https://{ref}")):
                    continue
                host = urlsplit(url).hostname
                role = _labelled_site(lines, index, match.start(), identity, ticker, issuer_quote) if issuer_quote else None
                if role is None:
                    role = _contact_site(lines, index, match, host, matches_issuer, first_page=page == 1)
                if role:
                    yield url, source_anchor(
                        edition, page=page, quote=line, locator=f"PDF page {page}, line {index + 1}",
                        published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                        issuer_quote=issuer_quote, exchange_quote=exchange_quote, role=role[0], role_quote=role[1], printed_url=ref,
                        rule="census-issuer-original-contact-format-v1",
                    )
