import unittest

from fluent.syntax import parse

from src.fluent_linter import linter


class TestAttributes(unittest.TestCase):
    def checkContent(self, config, content):
        ftl_linter = linter.Linter(
            "file.ftl", "root", config, content, linter.get_offsets_and_lines(content)
        )
        ftl_linter.visit(parse(content))

        return ftl_linter.results

    content = """
message-with-known-attribute =
    .label = Foo

# String has a known label but with different case, not a warning
message-with-known-attribute-case =
    .Label = Foo

# Warning: unknown attribute
message-with-unknown-attribute =
    .extralabel = Foo

# NO warning: unknown attribute, but commented
# .extralabel is known
message-with-unknown-attribute-commented =
    .extralabel = Foo
"""

    def testVA01(self):
        # Disabled by default
        self.assertEqual(self.checkContent({}, self.content), [])

        results = self.checkContent({"VA01": {"enabled": True}}, self.content)
        self.assertEqual(len(results), 1)
        self.assertIn("VA01", results[0])
        self.assertIn(".extralabel", results[0])
        self.assertIn("Message ID: message-with-unknown-attribute\n", results[0])
        self.assertRegex(results[0], r"line 11\scolumn\s5")

    def testVA01GroupComment(self):
        content = """
## .extralabel is used by a custom element

message-with-unknown-attribute =
    .extralabel = Foo
"""
        config = {"VA01": {"enabled": True}, "GC": {"disabled": True}}
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

    def testVA01CustomAttributes(self):
        config = {"VA01": {"enabled": True, "attributes": ["ExtraLabel"]}}
        results = self.checkContent(config, self.content)
        self.assertEqual(len(results), 0)

    def testVA01Exclusions(self):
        config = {
            "VA01": {
                "enabled": True,
                "exclusions": {"messages": ["message-with-unknown-attribute"]},
            }
        }
        results = self.checkContent(config, self.content)
        self.assertEqual(len(results), 0)
