import re
import unittest

from fluent.syntax import parse

from src.fluent_linter import linter


class TestFunctions(unittest.TestCase):
    def checkContent(self, config, content):
        ftl_linter = linter.Linter(
            "file.ftl", "root", config, content, linter.get_offsets_and_lines(content)
        )
        ftl_linter.visit(parse(content))

        return ftl_linter.results

    def positions(self, results):
        """Return a list of (rule, line, column) tuples."""
        positions = []
        for r in results:
            m = re.search(r"line (\d+)\scolumn\s(\d+)\s+Error \((\w+)\)", r)
            positions.append((m.group(3), int(m.group(1)), int(m.group(2))))
        return positions

    content = """# $count (Number) - Number of items.
number-valid = { NUMBER($count, minimumFractionDigits: 2, useGrouping: "false", style: "currency", currency: "EUR") } items
# $count (Number) - Number of items.
number-unknown = { NUMBER($count, maxFractionalUnits: 2) } items
# $count (Number) - Number of items.
number-values = { NUMBER($count, maximumFractionDigits: "2", minimumIntegerDigits: 1.5, style: "percentage", useGrouping: 0, currency: 1) }
# $date (Date) - A date.
datetime-valid = { DATETIME($date, month: "long", hour: "2-digit", hourCycle: "h23") }
# $date (Date) - A date.
datetime-invalid = { DATETIME($date, hour12: "false", month: "full", day: 2) }
# $count (Number) - Number of items.
other-function = { PLATFORM(foo: "bar") }
# $count (Number) - Number of items.
select-selector =
    { NUMBER($count, tpye: "ordinal") ->
        [one] { $count }st
       *[other] { $count }th
    }
# $count (Number) - Number of items.
nested-function = { NUMBER(NUMBER($count, tpye: "ordinal")) }
"""

    def testDisabledByDefault(self):
        self.assertEqual(self.checkContent({}, self.content), [])

    def testFN01FN02(self):
        config = {"FN01": {"enabled": True}, "FN02": {"enabled": True}}
        results = self.checkContent(config, self.content)
        self.assertEqual(
            self.positions(results),
            [
                ("FN01", 4, 35),
                ("FN02", 6, 34),
                ("FN02", 6, 62),
                ("FN02", 6, 89),
                ("FN02", 6, 110),
                ("FN02", 6, 126),
                ("FN01", 10, 38),
                ("FN02", 10, 55),
                ("FN02", 10, 70),
                ("FN01", 15, 22),
                ("FN01", 20, 43),
            ],
        )
        self.assertIn('Unknown NUMBER() option "maxFractionalUnits".', results[0])
        self.assertIn("Message ID: number-unknown", results[0])
        self.assertIn('expects a whole number without quotes, but got "2".', results[1])
        self.assertIn("expects a whole number without quotes, but got 1.5.", results[2])
        self.assertIn(
            'one of "decimal", "currency", "percent", but got "percentage".',
            results[3],
        )
        self.assertIn("expects a quoted string, but got 1.", results[5])
        self.assertIn('Unknown DATETIME() option "hour12".', results[6])

    def testSingleRule(self):
        results = self.checkContent({"FN01": {"enabled": True}}, self.content)
        self.assertEqual(
            {r for r, _, _ in self.positions(results)},
            {"FN01"},
        )
        self.assertEqual(len(results), 4)

        results = self.checkContent({"FN02": {"enabled": True}}, self.content)
        self.assertEqual(
            {r for r, _, _ in self.positions(results)},
            {"FN02"},
        )
        self.assertEqual(len(results), 7)

    def testExclusions(self):
        config = {
            "FN01": {"enabled": True, "exclusions": {"messages": ["number-unknown"]}},
            "FN02": {"enabled": True, "exclusions": {"files": ["file.ftl"]}},
        }
        results = self.checkContent(config, self.content)
        self.assertEqual(
            self.positions(results),
            [("FN01", 10, 38), ("FN01", 15, 22), ("FN01", 20, 43)],
        )

    def testTerms(self):
        content = """-term = { NUMBER($count, unknown: 2) }
"""
        results = self.checkContent({"FN01": {"enabled": True}}, content)
        self.assertEqual(len(results), 1)
        self.assertIn("Message ID: -term", results[0])

    def testWithoutFinalNewline(self):
        content = "valid-message = Item\nnumber-invalid = { NUMBER(1, unknown: 2) }"
        results = self.checkContent({"FN01": {"enabled": True}}, content)
        self.assertEqual(self.positions(results), [("FN01", 2, 30)])
