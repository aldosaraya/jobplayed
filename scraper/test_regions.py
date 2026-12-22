"""Region classifier tests (stdlib unittest, no deps).

Run:  python -m unittest discover -s scraper -p "test_*.py" -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scrape  # noqa: E402


class TestClassifyRegions(unittest.TestCase):
    def cls(self, title="", body="", location=""):
        return scrape.classify_regions(location, title, body)

    # ---- the four cases from the spec ----
    def test_remote_australia(self):
        self.assertEqual(self.cls(title="Remote - Australia"), ["oceania"])

    def test_remote_us_only(self):
        self.assertEqual(self.cls(title="Remote (US only)"), ["us-canada"])

    def test_anywhere_in_the_world(self):
        self.assertEqual(self.cls(title="Anywhere in the world"), ["worldwide"])

    def test_bare_remote_is_not_worldwide(self):
        self.assertEqual(self.cls(title="Remote"), ["other"])

    # ---- explicit worldwide ----
    def test_work_from_anywhere_body(self):
        self.assertEqual(
            self.cls(title="Engineer", body="Work from anywhere in the world. No timezone requirement."),
            ["worldwide"],
        )

    def test_marketing_worldwide_in_body_does_not_count(self):
        # "enterprises worldwide trust us" is company copy, not eligibility
        self.assertEqual(
            self.cls(title="FP&A Manager", body="leading enterprises worldwide trust us to secure clouds"),
            ["other"],
        )

    def test_country_beats_worldwide_phrase(self):
        # explicit US constraint wins over "anywhere" copy in the body
        self.assertEqual(
            self.cls(title="Sales Rep", body="Work from anywhere in the world!"),
            ["worldwide"],
        )
        self.assertEqual(
            self.cls(title="Remote - US only", body="Work from anywhere in the world"),
            ["us-canada"],
        )

    # ---- single regions ----
    def test_latam(self):
        self.assertEqual(self.cls(title="Account Director, LATAM"), ["latam"])
        self.assertEqual(self.cls(title="Translator", location="Puerto Rico (Fully Remote)"), ["latam"])
        self.assertEqual(self.cls(title="Sales Manager", body="Remote - South America"), ["latam"])

    def test_us_canada(self):
        self.assertEqual(self.cls(title="Commercial Rep", location="Chicago, IL"), ["us-canada"])
        self.assertEqual(self.cls(title="Engineer", body="Must be located in the United States or Canada"), ["us-canada"])
        self.assertEqual(self.cls(title="Support", location="Austin, Texas"), ["us-canada"])
        self.assertEqual(self.cls(title="SDR", location="Remote (EST hours)"), ["us-canada"])

    def test_europe_uk(self):
        self.assertEqual(self.cls(title="Designer", location="Remote - Europe or UK. CET timezone required."), ["europe-uk"])
        self.assertEqual(self.cls(title="Ops", location="Remote (UK)"), ["europe-uk"])

    def test_oceania(self):
        self.assertEqual(self.cls(title="Marketing Manager", location="Remote - Sydney, Australia"), ["oceania"])
        self.assertEqual(self.cls(title="Sales Director ANZ"), ["oceania"])

    def test_other_asia_africa_me(self):
        self.assertEqual(self.cls(title="Data Analyst", location="Remote (India)"), ["other"])
        self.assertEqual(self.cls(title="Support Agent - APAC", body="Open to candidates in Singapore or Japan"), ["other"])
        self.assertEqual(self.cls(title="Growth Manager", body="Remote - Nigeria"), ["other"])
        self.assertEqual(self.cls(title="LLM Engineer (Remote - Turkey)"), ["other"])

    # ---- multi-region ----
    def test_multi_region(self):
        self.assertEqual(
            self.cls(title="Social Content Creator",
                     body="offices in Buenos Aires, Kansas City, London, New York, São Paulo, Shanghai and Singapore"),
            ["us-canada", "europe-uk", "latam", "other"],
        )

    def test_emea(self):
        self.assertEqual(self.cls(title="Engineer", location="EMEA Remote"), ["europe-uk", "other"])

    def test_us_or_europe(self):
        self.assertEqual(self.cls(title="Engineer", location="Remote - US or Europe"), ["us-canada", "europe-uk"])

    # ---- false-positive guards ----
    def test_join_us_is_not_us(self):
        self.assertEqual(self.cls(title="Engineer", body="Join us to build great products"), ["other"])

    def test_primary_region_priority(self):
        self.assertEqual(scrape.primary_region(["other", "latam", "us-canada"]), "us-canada")
        self.assertEqual(scrape.primary_region(["other", "worldwide"]), "worldwide")
        self.assertEqual(scrape.primary_region([]), "other")

    def test_build_sets_region_regions_location(self):
        j = scrape.build("Remote - Australia", "Acme", "https://example.com/job/1", "test",
                         "Sydney, Australia", tags=["eng"], posted="2026-12-01")
        self.assertEqual(j["regions"], ["oceania"])
        self.assertEqual(j["region"], "oceania")
        self.assertEqual(j["location"], "Sydney, Australia")

    def test_build_bare_remote_goes_other(self):
        j = scrape.build("Software Engineer", "Acme", "https://example.com/job/2", "test", "Remote")
        self.assertEqual(j["regions"], ["other"])
        self.assertEqual(j["region"], "other")


if __name__ == "__main__":
    unittest.main()
