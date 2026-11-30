from hashlib import sha256
import os
from pathlib import Path
from unittest import TestCase

from au_ree_v3.documents import DocumentCache, DocumentError, EMBEDDED_ARTICLE_RULE
from au_ree_v3.sources import ContentStore


def _capture(body):
    content = b"<html><h1>Listing</h1><script>\n  " + body + b"\n</script></html>"
    return content, sha256(content).hexdigest()


class EmbeddedPublisherDocumentTest(TestCase):
    def test_preserves_exact_capture_and_both_physical_coordinates(self):
        content, digest = _capture(
            rb'var articleBody="<html lang=\x22en\x22><body>\n<p>150 Mt \/ &amp; 470 ppm<\/p>'
            rb'<p>literal \\x22 stays written<\/p><script>hidden()<\/script><\/body><\/html>";'
        )
        cache = DocumentCache()
        self.assertEqual([item.text for item in cache.html(content, digest).fragments], ["Listing"])
        document = cache.embedded_html(content, digest)
        self.assertIs(document, cache.embedded_html(content, digest))
        self.assertEqual(document.source_sha256, digest)
        self.assertEqual(
            [item.text for item in document.fragments], ["150 Mt / & 470 ppm", r"literal \x22 stays written"],
        )
        self.assertEqual(document.locate(1).method, EMBEDDED_ARTICLE_RULE)
        self.assertEqual(
            document.locate(1).locator,
            "HTML script content line 1, character 31, literal articleBody; decoded HTML fragment 1, line 2, character 4",
        )
        with self.assertRaisesRegex(DocumentError, "WRONG_SHA"):
            cache.embedded_html(content + b" ", digest)

    def test_never_uses_executable_or_ambiguous_definitions(self):
        for script in (
            rb'var articleBody="<html>approved</html>" + "<html>more</html>";',
            rb'var articleBody=getArticle();',
            rb'var articleBody="<html>approved</html>"; doSomethingElse();',
        ):
            content, digest = _capture(script)
            with self.subTest(script=script), self.assertRaisesRegex(DocumentError, "SINGLE_LITERAL"):
                DocumentCache().embedded_html(content, digest)
        content, digest = _capture(
            rb'var articleBody="<html>first</html>";</script><script>var articleBody="<html>second</html>";'
        )
        with self.assertRaisesRegex(DocumentError, "EXACT_EMBEDDED_ARTICLE_DECLARATION_REQUIRED"):
            DocumentCache().embedded_html(content, digest)

    def test_retained_lse_resource_positions(self):
        root = os.environ.get("AU_REE_ARCHIVED_PUBLICATION_ASSETS")
        if not root:
            self.skipTest("Requires the archived-publication exact CAS")
        digest = "e41fa365bd85fe16c468809804da59a3918326cd9990997e0c9ce8535b5e0950"
        content = ContentStore(Path(root)).read(digest)
        body = DocumentCache().embedded_html(content, digest)
        self.assertEqual(len(body.fragments), 1408)
        self.assertEqual(
            [body.locate(index).text.strip() for index in range(106, 112)],
            ["Total", "150", "470", "101", "10", "112"],
        )
        self.assertIn("70,400 tonnes of contained TREO", body.locate(13).text)
        self.assertIn("Effective Date of 22 October, 2026", body.locate(224).text)
        self.assertIn("HTML script content line 1031", body.locate(106).locator)
