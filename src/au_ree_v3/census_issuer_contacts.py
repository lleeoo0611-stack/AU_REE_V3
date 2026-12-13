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


def _printed_company_domains(issuer):
    """Match the corporate name in full, including standard national abbreviations."""
    label = re.sub(r"[^a-z0-9]", "", canonical_issuer_name(issuer).removesuffix(" ltd").removesuffix(" nl").removesuffix(" pty"))
    if label.startswith("australian"):
        suffix = label.removeprefix("australian")
        if len(suffix) >= 4:
            return {label, "aus" + suffix, "au" + suffix}
    return {label} if len(label) >= 5 else set()


def _company_contact(lines, index, host, identity):
    domain = host.removeprefix("www.")
    legal = re.compile(r"\b(?:ACN:?\s+\d{3}|ABN:?\s+\d{2}\s+\d{3})(?:\s+\d{3}){2}\b", re.I)
    footer = next((line for line in lines[max(0, index-4):index]
                   if identity.search(line) and legal.search(line)), "")
    if footer and re.search(r"\|\s*Page\s+\d+\s+of\s+\d+\s*$", lines[index], re.I):
        return "REGISTERED_COMPANY_FOOTER", footer, footer
    preceding = lines[max(0, index-4):index]
    company = next((line for line in preceding if identity.search(line)), "")
    registration = next((line for line in preceding if legal.search(line)), "")
    if company and registration and not any(_EXTERNAL_SECTION.search(line) for line in preceding):
        return "ISSUER_DIRECTORY", company, registration
    contact = lines[index:index+13]
    name = next((line for line in contact if identity.search(line)), "")
    mail = re.compile(rf"\b[\w.+-]+@{re.escape(domain)}(?![\w.-])", re.I)
    email = next((line for line in contact if mail.search(line)), "")
    if name and email and not any(_EXTERNAL_SECTION.search(line) for line in contact):
        return "ISSUER_CONTACT_DOMAIN", name, email


def _registered_footer(lines, index, host, identity, listing):
    block = _company_contact(lines, index, host, identity)
    if block:
        return block
    issuer = listing if identity.search(listing) else ""
    following = [line for line in lines[index+1:] if line]
    if not issuer or len(following) != 1:
        return
    address = following[0]
    if re.search(r"\b[A-Z]{2,3} \d{4} Australia$|^ACN:?\s*\d{3} \d{3} \d{3}$", address):
        return "ISSUER_COVER_FOOTER", issuer, address


def corroborated_company_sites(project, edition, survey, temporal):
    """Verify a standalone publisher domain against its legal footer or contact block."""
    if project.project_id not in edition["project_ids"]:
        return
    identity = _literal_identity(project.developer)
    if not identity:
        return
    ticker = project.listing_code
    exchange = re.compile(rf"\bASX\s*:\s*{re.escape(ticker)}\b", re.I) if ticker else None
    domains = _printed_company_domains(project.developer)
    for page, native in enumerate(survey.pages(edition["sha256"])[:3], 1):
        lines = [" ".join(line.split()) for line in native.splitlines()]
        listing = max((line for line in lines if exchange and exchange.search(line)
                       and not _EXTERNAL_SECTION.search(line)), key=lambda line: bool(identity.search(line)), default="")
        if ticker and not listing:
            continue
        for index, line in enumerate(lines):
            ref = line.split("|", 1)[0].strip().removeprefix(f"{page} ")
            if not _LINK.fullmatch(ref):
                continue
            url = public_source_url(ref if "://" in ref else "https://" + ref)
            host = urlsplit(url).hostname if url else None
            label, _, suffix = (host or "").removeprefix("www.").partition(".")
            if label not in domains or suffix not in {"com.au", "au", "com", "net", "net.au", "co.uk"}:
                continue
            if contact := _registered_footer(lines, index, host, identity, listing):
                role, issuer, witness = contact
                yield url, source_anchor(
                    edition, page=page, quote=line, locator=f"PDF page {page}, line {index+1}",
                    published_at=temporal.publication_date or "", temporal_decision_id=temporal.decision_id,
                    issuer_quote=issuer, exchange_quote=listing, role=role, role_quote=witness,
                    printed_url=ref, as_printed_only=True, rule="census-corporate-contact-block-v1",
                )
