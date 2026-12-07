import unittest

from fluent.syntax import parse

from src.fluent_linter import linter


class TestCommentVariables(unittest.TestCase):
    def checkContent(self, config, content):
        ftl_linter = linter.Linter(
            "path", "root", config, content, linter.get_offsets_and_lines(content)
        )
        ftl_linter.visit(parse(content))

        return ftl_linter.results

    def testVC01(self):
        content = """
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

### $var doesn't count towards commented placeables

message-without-comment = This string has a { $var }
"""
        config = {
            "VC": {
                "disabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("VC01" in results[0])

        results = self.checkContent({}, content)
        self.assertEqual(len(results), 0)

    def testVC02(self):
        content = """


## Variables:
## $foo-group (String): group level comment

# Variables:
# $foo1 (String): just text
message-with-comment = This string has a { $foo1 }

message-with-group-comment = This string has a { $foo-group }
"""
        config = {
            "VC": {
                "disabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

    def testVC03(self):
        content = """
select-without-comment1 = {
    $select1 ->
        [t] Foo
       *[s] Bar
}

select-without-comment2 = {
    $select2 ->
        [t] Foo { $select2 }
       *[s] Bar
}
"""
        config = {
            "VC": {
                "disabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 2)
        self.assertTrue("VC01" in results[0])
        self.assertTrue("$select1" in results[0])
        self.assertTrue("$select2" in results[1])

        results = self.checkContent({}, content)
        self.assertEqual(len(results), 0)

    def testVC04(self):
        content = """
message-attribute-without-comment =
    .label = This string as { $attr }

# Variables:
# $attr (String): just text
message-attribute-with-comment =
    .label = This string as { $attr }
"""
        config = {
            "VC": {
                "disabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("VC01" in results[0])
        self.assertTrue("$attr" in results[0])

        results = self.checkContent({}, content)
        self.assertEqual(len(results), 0)

    def testVC06(self):
        # A term reference occurring mid-message must not drop variables
        # collected before it: both $name and $count should be flagged.
        content = """
message-with-term-ref = Hello { $name }, see { -brand } now with { $count } items.
"""
        config = {
            "VC": {
                "disabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("VC01" in results[0])
        self.assertTrue("$name" in results[0])
        self.assertTrue("$count" in results[0])

        # When the comment documents both variables, no error is reported even
        # though a term reference appears between them.
        content = """
# Variables:
# $name (String): the user name
# $count (Number): number of items
message-with-term-ref = Hello { $name }, see { -brand } now with { $count } items.
"""
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

    def testVC05(self):
        content = """
message-selection-function =
  { PLATFORM() ->
      [macos] foo
     *[other] bar
  }
"""
        config = {
            "VC": {
                "disabled": False,
            }
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 0)

    def testVC07(self):
        # Comments and variables in terms must not be carried over to the
        # following message.
        content = """
## Terms are not checked for variables, no need for comments.

-term-without-comment1 = { $term1 }
-term-without-comment2 = {
    $select2 ->
        [t] Foo { $term2 }
       *[s] Bar
}

# Variables:
# $message1 (String) - Just text
message-with-comment = This string has a { $message1 }

# This comment is not necessary, just making sure it doesn't get carried over
# to the following message which uses the same variable.
#
# Variables:
# $term-message (string) - Text
-term-with-variable = { $term-message }
message-without-comment = This string has a { $term-message }
"""
        config = {
            "VC": {
                "disabled": False,
            },
            "GC": {
                "disabled": True,
            },
        }
        results = self.checkContent(config, content)
        self.assertEqual(len(results), 1)
        self.assertTrue("VC01" in results[0])
        self.assertTrue("message-without-comment" in results[0])
        self.assertTrue("$term-message" in results[0])
        self.assertTrue("$term1" not in results[0])
