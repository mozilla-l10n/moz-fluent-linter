import contextlib
import io
import os
import tempfile
import unittest

from fluent.syntax import parse

from src.fluent_linter import linter


class TestBrands(unittest.TestCase):
    def checkContent(self, config, content, brand_names=()):
        ftl_linter = linter.Linter(
            "file.ftl",
            "root",
            config,
            content,
            linter.get_offsets_and_lines(content),
            brand_names,
        )
        ftl_linter.visit(parse(content))

        return ftl_linter.results

    def testCO01(self):
        content = """
bad-firefox1 = Welcome to Firefox

# Comment should be ignored when displaying the offset of the error
bad-firefox2 = Welcome to Firefox again
bad-firefox2b = <span>Welcome to Firefox<span> again
bad-firefox3 = <b>Firefox</b>
bad-firefox-excluded = <b>Firefox</b>

bad-mozilla1 = Welcome to Mozilla
bad-mozilla2 = Welcome to Mozilla again
bad-mozilla2b = <span>Welcome to Mozilla</span> again
bad-mozilla3 = <b>Mozilla</b>

good-firefox1 = Welcome to { -brand-firefox }
good-firefox2 = Welcome to { firefox-message }

good-mozilla1 = Welcome to { -brand-mozilla }
good-mozilla2 = Welcome to { mozilla-message }

bad-monitor = Monitor your email
good-monitor = Monitored emails
good-monitor2 = Set up your monitor.

bad-account = Set up your { -brand-short-name } account
good-account = Set up your { -brand-short-name }. Account.
good-account2 = Set up your { -brand-short-name } Account.
"""

        config = {
            "CO01": {
                "enabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        config = {
            "CO01": {
                "enabled": True,
                "brands": ["Firefox", "Mozilla", "{ -brand-short-name } account"],
                "exclusions": {
                    "messages": ["bad-firefox-excluded"],
                },
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 9)
        self.assertTrue("CO01" in results[0])
        self.assertTrue("Firefox" in results[0])
        self.assertTrue("line 4" in results[1])
        self.assertTrue("bad-firefox2" in results[1])
        self.assertTrue("Mozilla" in results[5])
        self.assertTrue("{ -brand-short-name } account" in results[8])

        config = {
            "CO01": {
                "enabled": True,
                "brands": ["Firefox", "Mozilla"],
                "exclusions": {
                    "files": ["file.ftl"],
                },
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        config = {"CO01": {"enabled": True, "brands": ["Monitor"], "exclusions": {}}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("bad-monitor" in results[0])
        self.assertTrue("good-monitor" not in results[0])

    brands_ftl = """# These are brands used in the fluent-lint test

-brand-first = Firefox
-brand-second = Thunderbird
-brand-third = Mozilla
-brand-plural =
    { $plural-form ->
        [true] Smart Windows
       *[false] Smart Window
    }
-brand-unsupported =
    Unsupported { $case ->
        [first] Alpha
       *[other] Beta
    }
-brand-nested =
    { $case ->
        [first]
            { $plural ->
                [true] Gammas
               *[false] Gamma
            }
       *[other] Delta
    }
-brand-reference = { -brand-first } Epsilon
-brand-variant-reference =
    { $case ->
        [first] { -brand-first } Zeta
       *[other] Eta
    }
"""

    def testGetBrandNames(self):
        with tempfile.TemporaryDirectory() as tmp:
            brand_file = os.path.join(tmp, "brands.ftl")
            with open(brand_file, "w", encoding="utf-8") as f:
                f.write(self.brands_ftl)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                brands = linter.get_brand_names(
                    [brand_file, os.path.join(tmp, "missing.ftl")]
                )
        self.assertIn("Brand file not found", output.getvalue())
        self.assertEqual(
            brands,
            {"Firefox", "Thunderbird", "Mozilla", "Smart Windows", "Smart Window"},
        )

    def testCO01BrandFiles(self):
        brand_names = {
            "Firefox",
            "Thunderbird",
            "Mozilla",
            "Smart Windows",
            "Smart Window",
        }
        content = """bad-firefox1 = Welcome to Firefox
bad-thunderbird1 = <span>Welcome to Thunderbird</span> again
bad-smart-window1 = Open a new Smart Window
bad-smart-window2 = Close all Smart Windows
good-smart-window1 = Open a new { -smart-window-brand-name }
good-smart-window2 = Close all { -smart-window-brand-name(plural-form: "true") }
good-smart-window3 = Open a smart window in lowercase
good-unsupported-term = Unsupported Alpha Beta
good-nested-term = Gamma Gammas Delta
good-reference-term = Epsilon Zeta Eta

-brand-firefox = Firefox
"""
        # Brand names are ignored if the rule is disabled
        config = {"CO01": {"enabled": False}}
        self.assertEqual(self.checkContent(config, content, brand_names), [])

        config = {"CO01": {"enabled": True, "brands": ["Mozilla"]}}
        results = self.checkContent(config, content, brand_names)
        self.assertEqual(len(results), 4)
        self.assertIn("bad-firefox1", results[0])
        self.assertIn("(Firefox)", results[0])
        self.assertIn("bad-thunderbird1", results[1])
        self.assertIn("(Smart Window)", results[2])
        self.assertIn("(Smart Windows)", results[3])

    def testCO01BrandFilesRegexCharacters(self):
        # Brand names from files are matched literally
        config = {"CO01": {"enabled": True}}
        content = """
bad-plus = Try Firefox+ today
good-plus = Try Firefox today
"""
        results = self.checkContent(config, content, {"Firefox+"})
        self.assertEqual(len(results), 1)
        self.assertIn("bad-plus", results[0])
