from unittest import TestCase

from tools.survey_study_products import product_locations


class StudyProductLocatorTests(TestCase):
    def test_retains_wrapped_product_and_transport_context(self):
        source = ("The plant would produce a\n"
                  "heavy mineral concentrate\n"
                  "for rail transport to the downstream refinery.")
        location, = product_locations(source)
        self.assertEqual(location["line"], 2)
        self.assertEqual(location["context_lines"], [1, 3])
        self.assertEqual(location["quote"], "heavy mineral concentrate")
        self.assertIn("TRANSPORT_OR_UPGRADING", location["context_flags"])

    def test_retains_testwork_as_a_review_lead(self):
        source = "Pilot testing to produce mixed rare earth carbonate samples."
        location, = product_locations(source)
        self.assertIn("TEST_OR_SAMPLE", location["context_flags"])

    def test_ignores_mineralogy_without_a_product_cue(self):
        self.assertEqual(list(product_locations("Observed accessory monazite and xenotime.")), [])
