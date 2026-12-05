import re
import unittest

from fluent.syntax import parse

from src.fluent_linter import linter


class TestTypography(unittest.TestCase):
    def checkContent(self, config, content):
        ftl_linter = linter.Linter(
            "path", "root", config, content, linter.get_offsets_and_lines(content)
        )
        ftl_linter.visit(parse(content))

        return ftl_linter.results

    def testTE01(self):
        content = """
foo = bar's bar
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE01" in results[0])
        self.assertTrue("foo" in results[0])

        # Check exclusions
        config = {"TE01": {"exclusions": {"messages": ["foo"]}}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        content = """
foo = bar ' bar
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 0)

    def testTE02(self):
        content = """
foo = bar‘s bar
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE02" in results[0])
        self.assertTrue("foo" in results[0])

        # Check exclusions
        config = {"TE02": {"exclusions": {"messages": ["foo"]}}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        content = """
foo = bar ‘ bar
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 0)

    def testTE03(self):
        content = """
foo = bar 'bar' bar
"""
        # Quotes used as delimiters are not reported as apostrophes (TE01)
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE03" in results[0])
        self.assertTrue("foo" in results[0])

        # Check exclusions
        config = {
            "TE01": {"exclusions": {"messages": ["foo"]}},
            "TE03": {"exclusions": {"messages": ["foo"]}},
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

    def testTE04(self):
        content = """
foo = bar "bar" bar
# This shouldn't trigger an error
foo1 = { -someterm(capitalization: "uppercase") }
foo-datetime = Test: { DATETIME($timeChanged, day: "numeric", month: "long", year: "numeric") }
foo-number = { NUMBER($mem, maxFractionalUnits: 2) } MB
foo-empty = { "" }
foo-space = { "" } test
foo-curly1 = { "{" } test
foo-curly2 = { "}" } test
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE04" in results[0])
        self.assertTrue("foo" in results[0])

        # Check exclusions
        config = {"TE04": {"exclusions": {"messages": ["foo"]}}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

    def testTE05(self):
        content = """
foo = bar...
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE05" in results[0])

        # Check exclusions
        config = {"TE05": {"exclusions": {"messages": ["foo"]}}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        content = """
foo = bar…
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 0)

    def testTE01Disabled(self):
        """Test that TE01 can be disabled with enabled: false"""
        content = """
foo = bar's bar
"""
        # Rule enabled by default - should trigger error
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE01" in results[0])

        # Rule explicitly disabled - should not trigger error
        config = {"TE01": {"enabled": False}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        # Rule explicitly enabled - should trigger error
        config = {"TE01": {"enabled": True}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE01" in results[0])

    def testTE02Disabled(self):
        """Test that TE02 can be disabled with enabled: false"""
        content = """
foo = bar‘s bar
"""
        # Rule enabled by default - should trigger error
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE02" in results[0])

        # Rule explicitly disabled - should not trigger error
        config = {"TE02": {"enabled": False}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        # Rule explicitly enabled - should trigger error
        config = {"TE02": {"enabled": True}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE02" in results[0])

    def testTE03Disabled(self):
        """Test that TE03 can be disabled with enabled: false"""
        content = """
foo = bar 'test' bar
"""
        # Rule enabled by default - should trigger error
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE03" in results[0])

        # TE03 explicitly disabled - should not trigger error
        config = {"TE03": {"enabled": False}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        # TE03 explicitly enabled - should trigger error
        config = {"TE03": {"enabled": True}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE03" in results[0])

    def testTE04Disabled(self):
        """Test that TE04 can be disabled with enabled: false"""
        content = """
foo = bar "test" bar
"""
        # Rule enabled by default - should trigger error
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE04" in results[0])

        # Rule explicitly disabled - should not trigger error
        config = {"TE04": {"enabled": False}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        # Rule explicitly enabled - should trigger error
        config = {"TE04": {"enabled": True}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE04" in results[0])

    def testTE05Disabled(self):
        """Test that TE05 can be disabled with enabled: false"""
        content = """
foo = bar...
"""
        # Rule enabled by default - should trigger error
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE05" in results[0])

        # Rule explicitly disabled - should not trigger error
        config = {"TE05": {"enabled": False}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

        # Rule explicitly enabled - should trigger error
        config = {"TE05": {"enabled": True}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("TE05" in results[0])

    def positions(self, results):
        """Return a list of (rule, line, column) tuples."""
        positions = []
        for r in results:
            m = re.search(r"line (\d+)\scolumn\s(\d+)\s+Error \((\w+)\)", r)
            positions.append((m.group(3), int(m.group(1)), int(m.group(2))))
        return positions

    def testQuotesAroundPlaceables(self):
        content = """# $file (String) - File name.
bad-double-quote-variable = Open "{ $file }"
# $file (String) - File name.
bad-single-quote-variable = Open '{ $file }'
bad-double-quote-term = "{ -brand-short-name }" is ready
bad-single-quote-message = '{ other-message }' is ready
bad-apostrophe-after-term = { -brand-short-name }'s settings
bad-double-quote-attribute =
    .label = Open "{ -brand-short-name }"
# $count (Number) - Number of tabs.
bad-double-quote-select = "{ $count ->
    [one] tab
   *[other] tabs
  }" are open
# $count (Number) - Number of tabs.
bad-double-quote-variant = { $count ->
    [one] Close "{ $count }" tab
   *[other] Close tabs
  }
bad-double-quote-html = "<b>Bold</b>" text
bad-double-quote-multiline =
    Open "{ -brand-short-name }"
    now

# $file (String) - File name.
good-double-quote-variable = Open “{ $file }”
good-single-quote-term = ‘{ -brand-short-name }’ is ready
good-apostrophe-after-term = { -brand-short-name }’s settings
# $url (String) - Link URL.
good-html-attribute-variable = This is a <a href="{ $url }">link</a>
good-html-attribute-term = <a data-l10n-name="link" title="{ -brand-short-name }">Link</a>
good-function-call-quotes = Last modified: { DATETIME($timeChanged, month: "long") }
"""
        results = self.checkContent({}, content)
        self.assertEqual(
            self.positions(results),
            [
                ("TE04", 2, 29),
                ("TE03", 4, 29),
                ("TE04", 5, 25),
                ("TE03", 6, 28),
                ("TE01", 7, 29),
                ("TE04", 9, 14),
                ("TE04", 11, 27),
                ("TE04", 17, 11),
                ("TE04", 20, 25),
                ("TE04", 22, 1),
            ],
        )
        self.assertIn("Message ID: bad-double-quote-attribute", results[5])
        self.assertIn("Message ID: bad-double-quote-variant", results[7])

    def testQuotesAcrossHTML(self):
        content = """
bad-embedded-tag = Read more about <a data-l10n-name="privacy-policy"> our 'privacy' policy </a>.
bad-split-quotes = Read "more <b>about</b>" this
bad-split-apostrophe = The bee<b>'s</b> knees
good-embedded-tag = Read more about <a data-l10n-name="privacy-policy"> our privacy policy </a>.
"""
        results = self.checkContent({}, content)
        self.assertEqual(
            [r for r, _, _ in self.positions(results)], ["TE03", "TE04", "TE01"]
        )

    def testPatternsCheckedSeparately(self):
        # Value and attributes are separate patterns, each reported on its own.
        content = """
foo = bar's bar
    .label = bar's bar
    .title = OK
"""
        results = self.checkContent({}, content)
        self.assertEqual(self.positions(results), [("TE01", 2, 7), ("TE01", 3, 14)])

    def testTerms(self):
        content = """-excluded-term = Terms are checked too: "{ -brand-short-name }"
"""
        results = self.checkContent({}, content)
        self.assertEqual(len(results), 1)
        self.assertIn("TE04", results[0])
        self.assertIn("Message ID: -excluded-term", results[0])

        # Terms can be excluded using their ID (including the leading dash)
        config = {"TE04": {"exclusions": {"messages": ["-excluded-term"]}}}
        self.assertEqual(self.checkContent(config, content), [])

    def testExclusionsFiles(self):
        content = """
foo = bar 'bar' bar
bar = bar...
"""
        config = {"TE03": {"exclusions": {"files": ["path"]}}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertIn("TE05", results[0])

    def testExclusionsMessages(self):
        content = """excluded-double-quote = Open "{ -brand-short-name }"
excluded-double-quote-single-quote = 'Not excluded'
bad-double-quote-not-excluded = Open "{ -brand-short-name }"
"""
        config = {
            "TE04": {
                "exclusions": {
                    "messages": [
                        "excluded-double-quote",
                        "excluded-double-quote-single-quote",
                    ]
                }
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(self.positions(results), [("TE03", 2, 38), ("TE04", 3, 33)])
