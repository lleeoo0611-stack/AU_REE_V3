"""Read structured public feed locators without opening network links."""

import csv
from io import StringIO
from xml.etree import ElementTree


def _xml_tag(tag):
    return tag.rsplit("}", 1)[-1]


def xml_feed_links(body):
    """Yield publisher-declared URLs from sitemaps, RSS and Atom feeds."""
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as error:
        raise ValueError("Invalid public XML feed") from error
    if _xml_tag(root.tag) not in {"sitemapindex", "urlset", "rss", "feed"}:
        raise ValueError("Unsupported public XML feed")
    for element in root.iter():
        tag = _xml_tag(element.tag)
        if tag in {"url", "sitemap"}:
            for child in element:
                if _xml_tag(child.tag) == "loc" and child.text:
                    yield child.text.strip(), "", None
        if tag in {"item", "entry"}:
            fields = {_xml_tag(child.tag): child.text for child in element if child.text}
            label = fields.get("title", "").strip()
            published = fields.get("published") or fields.get("pubDate") or fields.get("updated")
            for child in element:
                name = _xml_tag(child.tag)
                if name == "enclosure" and child.get("url"):
                    yield child.attrib["url"], label, published
                if name == "link" and (target := child.get("href") or child.text):
                    yield target.strip(), label, published


def csv_feed_links(body, policy):
    """Read configured feed columns as printed, including optional publication labels."""
    reader = csv.DictReader(StringIO(body.decode("utf-8-sig")))
    columns = policy["columns"]
    if not reader.fieldnames or columns["url"] not in reader.fieldnames:
        raise ValueError("The declared URL column is missing from the public CSV feed")
    for row in reader:
        if row.get(columns["url"]):
            yield row[columns["url"]], row.get(columns.get("title")) or "", row.get(columns.get("publication"))
