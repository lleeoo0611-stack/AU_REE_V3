"""Replay official announcement order and exact-edition publication dates."""

from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote

from .contracts.temporal import TemporalEvidence


PUBLICATION_SCHEMA = "asx-publisher-edition-record-v1"
INDEX_ROOT = "https://asx.api.markitdigital.com/asx-research/1.0"
ARCHIVE_ROOT = "https://www.asx.com.au/asx/v2/statistics/announcements.do"
_CODE = re.compile(r"[A-Z0-9]{3,6}")
_DOCUMENT = re.compile(r"[0-9]+-[0-9]+-[A-Za-z0-9]+")
_DATED_OFFICIAL_PDF = re.compile(r"https://announcements\.asx\.com\.au/asxpdf/(\d{8})/pdf/[A-Za-z0-9]+\.pdf")
_WEBLINK_FRAME = re.compile(r"(https://wcsecure\.weblink\.com\.au(?::443)?/Clients/([a-z0-9-]+))/headlineContents\.aspx\?", re.I)
_WEBLINK_CLOCK = re.compile(r"/Date\((\d{13})\)/")
NSW_PUBLIC_ATTACHMENT = "NSW_PLANNING_PORTAL_PUBLIC_ATTACHMENT"
_NSW_INDEX = re.compile(r"https://www\.planningportal\.nsw\.gov\.au/[a-z0-9-]+")
_NSW_ATTACHMENT = re.compile(
    r"https://majorprojects\.planningportal\.nsw\.gov\.au/prweb/PRRestService/mp/01/getContent"
    r"\?AttachRef=[A-Z0-9-]+%21(?P<file_day>\d{8})T\d{6}\.\d{3}\+GMT",
)


def index_url(code):
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise ValueError("Invalid registered ASX code")
    return f"{INDEX_ROOT}/companies/{code}/announcements?count=200"


def recent_index_url(code):
    """Request the recent public announcement feed without changing frozen index URLs."""
    return index_url(code).split("?", 1)[0] + "?count=20&market_price_distribution_consumed=true"


def is_index_url(url):
    return bool(re.fullmatch(rf"{re.escape(INDEX_ROOT)}/companies/{_CODE.pattern}/announcements\?count=200", url))


def archive_index_url(code, year):
    if not isinstance(code, str) or not _CODE.fullmatch(code) or type(year) is not int or not 2000 <= year <= 9999:
        raise ValueError("Invalid registered ASX code or archive calendar year")
    return f"{ARCHIVE_ROOT}?by=asxCode&asxCode={code}&timeframe=Y&year={year}"


def is_dated_asx_pdf(url):
    return bool(_DATED_OFFICIAL_PDF.fullmatch(url))


class _ArchiveIndex(HTMLParser):
    """Read headlines and immutable announcement IDs from the public archive table."""

    def __init__(self):
        super().__init__()
        self.captions = []
        self.period = []
        self.row = None
        self.field = None
        self.table = False
        self.records = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "span" and attributes.get("class") == "searchperiod":
            self.field = self.period
        elif tag == "table" and attributes.get("summary") == "Most recent company announcements":
            self.table = True
        elif self.table and tag == "caption":
            self.field = self.captions
        elif self.table and tag == "tr":
            self.row = {"date": [], "headline": [], "cells": 0}
        elif tag == "td" and self.row is not None:
            self.row["cells"] += 1
            if self.row["cells"] == 1:
                self.field = self.row["date"]
        elif tag == "a" and self.row is not None:
            link = re.fullmatch(r"/asx/v2/statistics/displayAnnouncement\.do\?display=pdf&idsId=(\d{8})",
                                attributes.get("href", ""))
            if link:
                self.row["key"] = link[1]
                self.field = self.row["headline"]

    def handle_data(self, data):
        if self.field is not None:
            self.field.append(data)

    def handle_endtag(self, tag):
        if tag in {"a", "td", "caption"} or tag == "span" and self.field is self.period:
            self.field = None
        if tag == "tr" and self.row is not None:
            if "key" in self.row:
                self.records.append(self.row)
            self.row = None
        if tag == "table":
            self.table = False


def parse_archive_index(raw, code, year):
    """Verify the advertised year and issuer, preserving only actual listed rows."""
    parser = _ArchiveIndex()
    parser.feed(raw.decode("utf-8"))
    if (" ".join(" ".join(parser.captions).split()) != f"Announcements released as {code}"
            or " ".join(" ".join(parser.period).split()) != f"Released between 01/01/{year} and 31/12/{year}"):
        raise ValueError("Official historical index does not attest the requested company and year")
    records = {}
    for row in parser.records:
        date_text = " ".join(row["date"]).strip().split(maxsplit=1)[0]
        published = datetime.strptime(date_text, "%d/%m/%Y").date()
        headline = " ".join(" ".join(row["headline"]).split())
        headline = re.sub(r"\s+\d+\s+pages?.*$", "", headline, flags=re.I)
        if published.year != year or row["key"] in records or not headline:
            raise ValueError("Official historical index lacks a unique in-year announcement")
        records[row["key"]] = {"document_id": row["key"], "archive_day": published.isoformat(), "headline": headline}
    return sorted(records.values(), key=lambda row: (row["archive_day"], row["document_id"]), reverse=True)


class _IssuerFrames(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []

    def handle_starttag(self, tag, attrs):
        if tag == "iframe":
            self.sources.append(dict(attrs).get("src", ""))


def weblink_archive_feed(issuer_html, frame_url, year, *, search=None):
    """Find the issuer's public archive account from its captured embedding page."""
    frames = _IssuerFrames()
    frames.feed(issuer_html.decode("utf-8"))
    match = _WEBLINK_FRAME.fullmatch(frame_url)
    if not match or frames.sources.count(frame_url) != 1 or type(year) is not int or not 2000 <= year <= 9999:
        raise ValueError("The issuer page does not uniquely embed the claimed archive account")
    if search is not None:
        return f"{match[1]}/HeadlineJsonP.aspx?hdGroup=0&numberHdPerPage=20&pageNumber=1&year={year}&search={quote(search, safe='')}", match[2]
    return f"{match[1]}/HeadlineJsonP.aspx?numberHdPerPage=20&pageNumber=1&hdGroup=0&year={year}&searchWord=", match[2]


def parse_weblink_archive(raw, code, account, year, timezone):
    """Read public archive JSON arguments without executing JavaScript."""
    wrapper = re.fullmatch(r"\s*wl_headlinesFunction\((.+)\)\s*;?\s*", raw.decode("utf-8-sig"), re.S)
    if not wrapper:
        raise ValueError("Unexpected issuer archive feed envelope")
    arguments = json.loads("[" + wrapper[1] + "]")
    if (len(arguments) not in (2, 4) or any(not isinstance(item, dict) for item in arguments)
            or not isinstance(arguments[0].get("headlines"), list)):
        raise ValueError("Unexpected issuer archive feed arguments")
    if len(arguments) == 4 and not all(set(item) == {key} and type(item[key]) is int
                                      for item, key in zip(arguments[2:], ("maxYear", "minYear"))):
        raise ValueError("Unexpected issuer archive year bounds")
    locator = re.compile(rf"https://wcsecure\.weblink\.com\.au/clients/{re.escape(account)}/headline\.aspx\?headlineid=\d+", re.I)
    records = []
    for row in arguments[0]["headlines"]:
        if not isinstance(row, dict) or row.get("Symbol") != code:
            continue
        timestamp, url, title = (row.get(key) for key in ("datetime", "pdfLink", "HeadlineText"))
        if not all(isinstance(value, str) for value in (timestamp, url, title)):
            continue
        clock = _WEBLINK_CLOCK.fullmatch(timestamp)
        if not clock or not locator.fullmatch(url):
            continue
        day = datetime.fromtimestamp(int(clock[1]) // 1000, UTC).astimezone(timezone).date()
        title = " ".join(title.split())
        size = row.get("fileSize")
        if day.year == year and title and type(size) is int and size > 0:
            records.append({"url": url, "headline": title, "archive_day": day.isoformat(), "bytes": size})
    return records


def file_url(document_key):
    if not isinstance(document_key, str) or not _DOCUMENT.fullmatch(document_key):
        raise ValueError("Invalid official ASX document key")
    return f"{INDEX_ROOT}/file/{document_key}"


def _issuer_index(raw, code):
    issuer = json.loads(raw)["data"]
    if (issuer["symbol"] != code or not issuer["displayName"].strip() or not issuer.get("xid")
            or not isinstance(issuer["items"], list)):
        raise ValueError("Official ASX index differs from its requested issuer")
    return issuer


def parse_recent_index(raw, code):
    """Read public PDF locators and timezone-aware release timestamps from the recent feed."""
    for entry in _issuer_index(raw, code)["items"]:
        if not isinstance(entry, dict):
            continue
        title = entry.get("headline")
        if not isinstance(title, str) or not title.strip():
            continue
        timestamp = entry.get("documentReleaseDate") or entry.get("date")
        try:
            instant = datetime.fromisoformat(timestamp)
        except (TypeError, ValueError):
            continue
        if instant.utcoffset() is None:
            continue
        url = entry.get("url")
        if not isinstance(url, str) or not (is_dated_asx_pdf(url) or
                                             re.fullmatch(rf"{re.escape(INDEX_ROOT)}/file/{_DOCUMENT.pattern}", url)):
            try:
                url = file_url(entry.get("documentKey"))
            except ValueError:
                continue
        yield title, instant, url


def parse_index(raw, code):
    issuer = _issuer_index(raw, code)
    seen = set()
    for entry in issuer["items"]:
        key = entry["documentKey"]
        instant = datetime.fromisoformat(entry["date"])
        if not isinstance(key, str) or instant.utcoffset() is None or key and key in seen:
            raise ValueError("Announcement needs a unique official document key and timestamp")
        if key:
            seen.add(key)
    return issuer


def _shift_calendar_months(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def current_window_start(cutoff, months=12):
    """Return the first local day in a trailing calendar-month research window."""
    return _shift_calendar_months(cutoff, -months) + timedelta(days=1)


def completed_months(publication, cutoff):
    """Count completed calendar months, using the last day for shorter months."""
    if publication > cutoff:
        raise ValueError("Publication after the research cutoff has no announcement age")
    elapsed = (cutoff.year - publication.year) * 12 + cutoff.month - publication.month
    return elapsed - (_shift_calendar_months(publication, elapsed) > cutoff)


def select_latest(issuer, cutoff, timezone, *, months=12):
    beginning = current_window_start(cutoff, months)
    window = {}
    for row in issuer["items"]:
        instant = datetime.fromisoformat(row["date"])
        if beginning <= instant.astimezone(timezone).date() <= cutoff:
            window.setdefault(instant, []).append(row)
    if not window:
        times = [datetime.fromisoformat(row["date"]).astimezone(timezone).date() for row in issuer["items"]]
        return None, "INDEX_DOES_NOT_COVER_CUTOFF" if times and min(times) > cutoff else "NO_ANNOUNCEMENT_IN_WINDOW"
    latest = window[max(window)]
    if len(latest) != 1:
        return None, "ANNOUNCEMENT_ORDER_AMBIGUOUS"
    if not _DOCUMENT.fullmatch(latest[0]["documentKey"]):
        return None, "LATEST_ANNOUNCEMENT_PDF_KEY_UNAVAILABLE"
    return latest[0], None


def _nsw_public_attachment(record, receipt, timezone):
    index = record["index"]
    url, body = index["url"], index["body"]
    if (not _NSW_INDEX.fullmatch(url) or index["final_url"] != url or index["http_status"] != 200
            or sha256(body.encode("utf-8")).hexdigest() != index["sha256"]):
        raise ValueError("Planning Portal witness does not reproduce the captured official public record")
    matches = re.findall(r"<article\b[^>]*>(.*?)</article>", body, re.S)
    if len(matches) != 1:
        raise ValueError("Planning Portal attachment lacks a unique official index entry")
    article = matches[0]
    dates = re.findall(r'<time\s+datetime="([^"]+)"', article)
    hrefs = re.findall(r'<h3>Content Url</h3>\s*<a href="([^"]+)"', article)
    if (len(dates) != 1 or len(hrefs) != 1 or not re.search(r"<h3>Is Public</h3>\s*On\s*</div>", article)
            or unescape(hrefs[0]) != receipt["final_url"] or receipt["requested_url"] != receipt["final_url"]):
        raise ValueError("Planning Portal index does not identify an exact public attachment")
    attachment = _NSW_ATTACHMENT.fullmatch(receipt["final_url"])
    submitted = datetime.fromisoformat(dates[0])
    if not attachment or submitted.utcoffset() is None:
        raise ValueError("Planning Portal attachment lacks a dated immutable version")
    published = submitted.astimezone(timezone).date()
    if date.fromisoformat(attachment["file_day"]) > published:
        raise ValueError("Planning Portal index date predates the referenced attachment version")
    return published, url


def verify_publisher_edition(record, *, receipt, edition, timezone, reference_sha):
    """An official versioned locator binds publisher time to captured bytes."""
    if (record.get("schema") != PUBLICATION_SCHEMA or record["source_sha256"] != edition["sha256"]
            or record["capture_sha256"] != edition["receipt_sha256"] or edition.get("same_url_predecessor_sha256")
            or receipt["requested_url"] != edition["url"] or receipt["final_url"] != edition["final_url"]):
        raise ValueError("Publisher evidence differs from the exact captured edition")
    if record["kind"] == "ASX_OFFICIAL_INDEX":
        index = record["index"]
        raw = index["body"].encode("utf-8")
        if (index["url"] != index_url(record["code"]) or index["final_url"] != index["url"]
                or index["http_status"] != 200 or sha256(raw).hexdigest() != index["sha256"]):
            raise ValueError("Publisher evidence does not reproduce the captured official index")
        choices = [row for row in parse_index(raw, record["code"])["items"] if row["documentKey"] == record["document_key"]]
        url = file_url(record["document_key"])
        if len(choices) != 1 or receipt["requested_url"] != url or receipt["final_url"] != url:
            raise ValueError("Publisher index does not identify the exact immutable PDF acquisition")
        published = datetime.fromisoformat(choices[0]["date"]).astimezone(timezone).date()
        reference = f"{index['url']}#{record['document_key']}"
    elif record["kind"] == "ASX_DATED_EDITION_PATH":
        match = _DATED_OFFICIAL_PDF.fullmatch(receipt["final_url"])
        if match is None:
            raise ValueError("Source lacks a dated official ASX PDF edition path")
        published, reference = date.fromisoformat(match[1]), receipt["final_url"]
    elif record["kind"] == NSW_PUBLIC_ATTACHMENT:
        published, reference = _nsw_public_attachment(record, receipt, timezone)
    else:
        raise ValueError("Unknown official ASX publication evidence")
    return TemporalEvidence(edition["sha256"], "PUBLISHER_EDITION_RECORD", published.isoformat(), reference, reference_sha)


# Public entry points for evidence-bound Census readback.
IssuerFrames = _IssuerFrames
