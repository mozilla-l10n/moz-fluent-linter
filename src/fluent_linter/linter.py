# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

# This script is largely based on the Fluent Linter used in mozilla-central
# https://firefox-source-docs.mozilla.org/code-quality/lint/linters/fluent-lint.html

import argparse
import bisect
import os
import re
import sys

from html.parser import HTMLParser

import yaml

from fluent.syntax import ast, parse, serializer, visitor


try:
    from fluent_linter import version
except Exception:
    version = "--"


# Options supported by the NUMBER() and DATETIME() built-in functions (see
# FluentNumberOptions::merge and FluentDateTimeOptions::merge in Gecko). Unknown
# options and invalid values are silently ignored at runtime. Options marked
# int take a whole number, str any quoted string, and the others one of the
# listed values.
DATETIME_STYLE = ("full", "long", "medium", "short")
DATETIME_TEXT = ("long", "short", "narrow")
DATETIME_NUMERIC = ("numeric", "2-digit")
FUNCTION_OPTIONS = {
    "NUMBER": {
        "type": ("cardinal", "ordinal"),
        "style": ("decimal", "currency", "percent"),
        "currency": str,
        "currencyDisplay": ("symbol", "code", "name"),
        "useGrouping": ("true", "false"),
        "minimumIntegerDigits": int,
        "minimumFractionDigits": int,
        "maximumFractionDigits": int,
        "minimumSignificantDigits": int,
        "maximumSignificantDigits": int,
    },
    "DATETIME": {
        "dateStyle": DATETIME_STYLE,
        "timeStyle": DATETIME_STYLE,
        "hourCycle": ("h11", "h12", "h23", "h24"),
        "weekday": DATETIME_TEXT,
        "era": DATETIME_TEXT,
        "year": DATETIME_NUMERIC,
        "month": DATETIME_NUMERIC + DATETIME_TEXT,
        "day": DATETIME_NUMERIC,
        "hour": DATETIME_NUMERIC,
        "minute": DATETIME_NUMERIC,
        "second": DATETIME_NUMERIC,
        "timeZoneName": ("long", "short"),
    },
}

# Attributes designed for localized content (VA01).
KNOWN_ATTRIBUTES = [
    "label",
    "value",
    "accesskey",
    "alt",
    "title",
    "tooltiptext",
    "placeholder",
    "aria-label",
    "aria-description",
    "aria-valuetext",
    "style",
    # For XUL key/command setup.
    "key",
    "keycode",
    # For download filenames:
    "download",
    # Used in the Firefox prefs
    "searchkeywords",
    # Used by search-textbox.js
    "searchbuttonlabel",
    # Used in toolbar customization.
    "toolbarname",
    # Used in moz-message-bar.
    "message",
    # Used in dialogs (should be moved to using fluent IDs though)
    "buttonlabelaccept",
    "buttonaccesskeyaccept",
    "buttonlabelcancel",
    "buttonaccesskeycancel",
    "buttonlabelextra2",
    "buttonaccesskeyextra2",
    # Used in app menu notifications (should be moved to use fluent IDs)
    "buttonlabel",
    "buttonaccesskey",
    "secondarybuttonlabel",
    "secondarybuttonaccesskey",
    # Commonly used in Lit-based web components
    "heading",
    "description",
]


class TextElementHTMLParser(HTMLParser):
    """HTML Parser for patterns.

    Patterns may contain embedded HTML tags, which can include quotes in
    attributes. We only want to check the actual text.
    """

    def __init__(self):
        super().__init__()
        self.extracted_text = []

    def handle_data(self, data):
        self.extracted_text.append(data)


class MLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.reset()
        self.strict = False
        self.convert_charrefs = True
        self.fed = []

    def handle_data(self, d):
        self.fed.append(d)

    def get_data(self):
        return " ".join(self.fed)


class Linter(visitor.Visitor):
    """Fluent linter implementation.

    This subclasses the Fluent AST visitor. Methods are called corresponding
    to each type of node in the Fluent AST. It is possible to control
    whether a node is recursed into by calling the generic_visit method on
    the superclass.

    See the documentation here:
    https://www.projectfluent.org/python-fluent/fluent.syntax/stable/usage.html
    """

    def __init__(
        self, path, root_folder, config, contents, offsets_and_lines, brand_names=()
    ):
        super().__init__()
        self.path = path
        self.root_folder = root_folder
        self.config = config
        self.contents = contents
        self.offsets_and_lines = offsets_and_lines

        self.results = []
        self.identifier_re = re.compile(r"[a-z0-9-]+")
        self.apostrophe_re = re.compile(r"\w'")
        self.incorrect_apostrophe_re = re.compile(r"\w\u2018\w")
        self.single_quote_re = re.compile(r"'(.+)'")
        self.double_quote_re = re.compile(r"\".+\"")
        self.ellipsis_re = re.compile(r"\.\.\.")

        if "CO01" in config and config["CO01"]["enabled"]:
            config_brands = config["CO01"].get("brands", [])
            term_brands = sorted(set(brand_names) - set(config_brands))
        else:
            config_brands = []
            term_brands = []
        # Precompile brand patterns once: plain brands match on word boundaries,
        # brands containing regex metacharacters are treated as regular expressions.
        self.brand_patterns = []
        for brand in config_brands:
            if brand == re.escape(brand):
                self.brand_patterns.append((brand, re.compile(r"\b" + brand + r"\b")))
            else:
                self.brand_patterns.append((brand, re.compile(brand)))
        # Brand names extracted from terms (see brand_files) are always plain
        # text, so they're matched literally, not preceded or followed by a
        # word character.
        for brand in term_brands:
            self.brand_patterns.append(
                (brand, re.compile(r"(?<!\w)" + re.escape(brand) + r"(?!\w)"))
            )

        if "CO02" in config and config["CO02"]["enabled"]:
            # Transform lowercase
            banned_words = [word.lower() for word in config["CO02"]["words"]]
        else:
            banned_words = []
        # Precompile banned word patterns once (matched case-insensitively).
        self.banned_word_patterns = [
            (word, re.compile(r"\b" + word + r"\b")) for word in banned_words
        ]

        self.ids = []
        # ID of the message currently being visited (None when in a term or
        # before any message/term has been seen).
        self.last_message_id = None
        # ID of the term currently being visited (None when in a message).
        self.last_term_id = None

        # Attributes designed for localized content (VA01)
        self.known_attributes = {
            a.lower()
            for a in KNOWN_ATTRIBUTES + config.get("VA01", {}).get("attributes", [])
        }

        self.state = {
            # The resource comment should be at the top of the page after the license.
            "node_can_be_resource_comment": True,
            # Group comments must be followed by a message. Two group comments are not
            # allowed in a row.
            "can_have_group_comment": True,
            # If currently looking at a term
            "is_term": False,
            # Comment bound to the current message
            "comment": "",
            # The current group comment
            "group_comment": "",
            # Variables in the current message
            "variables": [],
        }

        # Set this to true to debug print the root node's json. This is useful for
        # writing new lint rules, or debugging existing ones.
        self.debug_print_json = False

    def exclude_message(self, rule, message_id, filename=None):
        """Check if message with ID should be ignored"""

        # Rule is not set in config or doesn't have exclusions
        if rule not in self.config or "exclusions" not in self.config[rule]:
            return False

        rule_exclusions = self.config[rule]["exclusions"]
        if filename in rule_exclusions.get("files", []):
            return True
        if message_id in rule_exclusions.get("messages", []):
            return True

        return False

    def entry_id(self):
        """ID of the message or term (prefixed with -) being visited."""
        if self.last_message_id is not None:
            return self.last_message_id
        if self.last_term_id is not None:
            return f"-{self.last_term_id}"
        return None

    def check_brands(self, node):
        # Serialize message without comments
        parts = []
        parts.append(f"{node.id.name} =")
        if node.value:
            parts.append(serializer.serialize_pattern(node.value))
        if node.attributes:
            for attribute in node.attributes:
                parts.append(serializer.serialize_attribute(attribute))
        parts.append("\n")

        # Remove HTML markup
        html_stripper = MLStripper()
        html_stripper.feed("".join(parts))
        cleaned_str = html_stripper.get_data()

        message_id = node.id.name

        # Check brand names on the serialized message, so it's possible to
        # also look for combination of text and terms.
        if not self.exclude_message("CO01", message_id, self.path):
            found_brands = []
            for brand, brand_re in self.brand_patterns:
                if brand_re.search(cleaned_str):
                    found_brands.append(brand)
            if found_brands:
                self.add_error(
                    node,
                    message_id,
                    "CO01",
                    "Strings should use the corresponding terms instead of"
                    f" hard-coded brand names ({', '.join(found_brands)})",
                )

    def visit_Pattern(self, node):
        # Check typography on the whole pattern, so that quotes and apostrophes
        # split across placeables or HTML tags are detected. Placeables are
        # replaced with a word, so that apostrophe checks still apply (e.g.
        # "{ -brand-short-name }'s" is checked as "foo's"), and Fluent syntax
        # inside placeables (function arguments, string literals) is ignored.
        # Patterns of select expression variants are checked on their own.
        parser = TextElementHTMLParser()
        parser.feed(
            "".join(
                el.value if isinstance(el, ast.TextElement) else "foo"
                for el in node.elements
            )
        )
        parser.close()
        text = "".join(parser.extracted_text)

        # To check for apostrophes, first remove pairs of straight quotes
        # used as delimiters.
        no_quotes_text = self.single_quote_re.sub("", text)
        checks = [
            (
                "TE01",
                self.apostrophe_re.search(no_quotes_text),
                "Strings with apostrophes should use foo\u2019s instead of foo's.",
            ),
            (
                "TE02",
                self.incorrect_apostrophe_re.search(text),
                "Strings with apostrophes should use foo\u2019s instead of foo\u2018s.",
            ),
            (
                "TE03",
                self.single_quote_re.search(text),
                "Single-quoted strings should use Unicode \u2018foo\u2019 instead of 'foo'.",
            ),
            (
                "TE04",
                self.double_quote_re.search(text),
                'Double-quoted strings should use Unicode \u201cfoo\u201d instead of "foo".',
            ),
            (
                "TE05",
                self.ellipsis_re.search(text),
                "Strings with an ellipsis should use the Unicode \u2026 character"
                " instead of three periods",
            ),
        ]
        entry_id = self.entry_id()
        for rule, found, message in checks:
            if (
                found
                and self.config.get(rule, {}).get("enabled", True)
                and not self.exclude_message(rule, entry_id, self.path)
            ):
                self.add_error(node, entry_id, rule, message)

        self.generic_visit(node)

    def generic_visit(self, node):
        node_name = type(node).__name__
        self.state["node_can_be_resource_comment"] = self.state[
            "node_can_be_resource_comment"
        ] and (
            # This is the root node.
            node_name == "Resource"
            # Empty space is allowed.
            or node_name == "Span"
            # Comments are allowed
            or node_name == "Comment"
        )

        if self.debug_print_json:
            import json

            print(json.dumps(node.to_json(), indent=2))
            # Only debug print the root node.
            self.debug_print_json = False

        super().generic_visit(node)

    def visit_Attribute(self, node):
        # Log errors if attributes are not supported
        if "SY05" in self.config and self.config["SY05"]["disabled"]:
            self.add_error(node, None, "SY05", "Attributes are not supported.")
        else:
            # Only visit values for Attribute nodes, the identifier comes from dom.
            self.visit(node.value)

    def visit_Comment(self, node):
        # This node is a comment with: "#"

        # Store the comment
        self.state["comment"] = node.content

    def visit_FunctionReference(self, node):
        # We don't recurse into function references, the identifiers there are
        # allowed to be free form. Only nested functions are visited, to check
        # their options.
        self.check_function_options(node)
        for arg in node.arguments.positional:
            if isinstance(arg, ast.FunctionReference):
                self.visit(arg)

    def check_function_options(self, node):
        name = node.id.name
        options = FUNCTION_OPTIONS.get(name)
        if options is None:
            return

        entry_id = self.entry_id()
        for arg in node.arguments.named:
            option = arg.name.name
            if option not in options:
                if self.config.get("FN01", {}).get(
                    "enabled", False
                ) and not self.exclude_message("FN01", entry_id, self.path):
                    self.add_error(
                        arg,
                        entry_id,
                        "FN01",
                        f'Unknown {name}() option "{option}". Supported options: '
                        f"{', '.join(options)}.",
                    )
                continue

            if not self.config.get("FN02", {}).get(
                "enabled", False
            ) or self.exclude_message("FN02", entry_id, self.path):
                continue

            expected = options[option]
            value = arg.value
            if expected is int:
                valid = isinstance(value, ast.NumberLiteral) and value.value.isdigit()
                description = "a whole number without quotes"
            elif expected is str:
                valid = isinstance(value, ast.StringLiteral)
                description = "a quoted string"
            else:
                valid = isinstance(value, ast.StringLiteral) and value.value in expected
                description = "one of " + ", ".join(f'"{v}"' for v in expected)
            if not valid:
                given = (
                    f'"{value.value}"'
                    if isinstance(value, ast.StringLiteral)
                    else value.value
                )
                self.add_error(
                    arg,
                    entry_id,
                    "FN02",
                    f"{name}() option {option} expects {description}, but got {given}.",
                )

    def visit_GroupComment(self, node):
        # This node is a comment with: "##"

        # Store the group comment
        self.state["group_comment"] = node.content

        # Skip if checks for group comments are disabled
        if "GC" in self.config and self.config["GC"]["disabled"]:
            return

        if not self.state["can_have_group_comment"]:
            self.add_error(
                node,
                None,
                "GC04",
                "Group comments (##) must be followed by at least one message or term. "
                "Make sure that a single group comment with multiple paragraphs is not "
                "separated by whitespace, as it will be interpreted as two different "
                "comments.",
            )
            return

        self.state["can_have_group_comment"] = False

        lines_after = get_newlines_count_after(node.span, self.contents)
        lines_before = get_newlines_count_before(node.span, self.contents)

        if node.span.end == len(self.contents) - 1:
            # The group comment is the last thing in the file.

            if node.content == "":
                # Empty comments are allowed at the end of the file.
                return

            self.add_error(
                node,
                None,
                "GC01",
                "Group comments (##) should not be at the end of the file, they should "
                "always be above a message. Only an empty group comment is allowed at "
                "the end of a file.",
            )
            return

        if lines_after != 2:
            self.add_error(
                node,
                None,
                "GC02",
                "Group comments (##) should be followed by one empty line.",
            )
            return

        if lines_before != 2:
            self.add_error(
                node,
                None,
                "GC03",
                "Group comments (##) should have an empty line before them.",
            )
            return

    def visit_Identifier(self, node):
        message_id = f"-{node.name}" if self.state["is_term"] else node.name
        if (
            "ID01" in self.config
            and self.config["ID01"]["enabled"]
            and not self.exclude_message("ID01", node.name, self.path)
            and not self.identifier_re.fullmatch(node.name)
        ):
            self.add_error(
                node,
                message_id,
                "ID01",
                "Identifiers may only contain lowercase characters and -",
            )

        if (
            "ID02" in self.config
            and self.config["ID02"]["enabled"]
            and not self.exclude_message("ID02", node.name, self.path)
            and len(node.name) < self.config["ID02"]["min_length"]
        ):
            self.add_error(
                node,
                message_id,
                "ID02",
                f"Identifiers must be at least {self.config['ID02']['min_length']} characters long",
            )

    def visit_Junk(self, node):
        annotations = " ".join([a.message for a in node.annotations])
        self.add_error(
            node,
            "",
            "JUNK",
            f"There are syntax errors causing parsing issues. {annotations}",
        )

    def visit_Message(self, node):
        self.state["is_term"] = False
        # There must be at least one message or term between group comments.
        self.state["can_have_group_comment"] = True
        self.last_message_id = node.id.name
        self.last_term_id = None

        # Check for duplicates
        if node.id.name in self.ids:
            self.add_error(
                node,
                node.id.name,
                "MI01",
                f"Identifier {node.id.name} is present more than once in the file.",
            )
        else:
            self.ids.append(node.id.name)

        # Check brand names (typography is checked in visit_Pattern)
        self.check_brands(node)
        super().generic_visit(node)

        # Check for attributes not designed for localized content. Do this
        # here, as visit_Attribute doesn't have access to the message's comment.
        if self.config.get("VA01", {}).get(
            "enabled", False
        ) and not self.exclude_message("VA01", node.id.name, self.path):
            comment = self.state["comment"] + self.state["group_comment"]
            for attr in node.attributes:
                if (
                    attr.id.name.lower() not in self.known_attributes
                    and f".{attr.id.name}" not in comment
                ):
                    self.add_error(
                        attr,
                        node.id.name,
                        "VA01",
                        "Use attributes designed for localized content directly."
                        " If script-based processing is necessary, add a comment"
                        f" explaining why. The linter didn't recognize: .{attr.id.name}",
                    )

        if "VC" in self.config and not self.config["VC"]["disabled"]:
            # Check if variables are referenced in comments
            if self.state["variables"]:
                comments = self.state["comment"] + self.state["group_comment"]
                missing_references = [
                    v for v in self.state["variables"] if f"${v}" not in comments
                ]
                if missing_references:
                    self.add_error(
                        node,
                        node.id.name,
                        "VC01",
                        "Messages including variables should have a comment "
                        "explaining what will replace the variable. "
                        "This can be either a message or group comment. "
                        "\n            Missing references: "
                        + ", ".join([f"${m}" for m in missing_references]),
                    )

        # Reset comment and variable references after reading the message
        self.state["comment"] = ""
        self.state["variables"] = []

    def visit_MessageReference(self, node):
        # Log errors if message references are not supported
        if "SY02" in self.config and self.config["SY02"]["disabled"]:
            self.add_error(node, None, "SY02", "Message references are not supported.")

        # We don't recurse into message references, the identifiers are either
        # checked elsewhere or are attributes and come from DOM.

    def visit_Placeable(self, node):
        if (
            "PS01" in self.config
            and not self.config["PS01"]["disabled"]
            and type(node.expression) not in [ast.SelectExpression]
        ):
            if isinstance(node.expression, ast.VariableReference):
                placeable_name = f"${node.expression.id.name}"
            elif isinstance(node.expression, ast.TermReference):
                placeable_name = f"-{node.expression.id.name}"
            else:
                placeable_name = node.expression.id.name
            if (node.span.start + 2) != node.expression.span.start:
                self.add_error(
                    node,
                    self.last_message_id,
                    "PS01",
                    f"Placeables should be preceded by exactly one space (`{{ {placeable_name} }}`).",
                )
            if (node.span.end - 2) != node.expression.span.end:
                self.add_error(
                    node,
                    self.last_message_id,
                    "PS01",
                    f"Placeables should be followed by exactly one space (`{{ {placeable_name} }}`).",
                )

        super().generic_visit(node)

    def visit_ResourceComment(self, node):
        # This node is a comment with: "###"

        # Skip if checks for group comments are disabled
        if "RC" in self.config and self.config["RC"]["disabled"]:
            return

        if not self.state["node_can_be_resource_comment"]:
            self.add_error(
                node,
                None,
                "RC01",
                "Resource comments (###) should be placed at the top of the file, just "
                "after the license header. There should only be one resource comment "
                "per file.",
            )
            return

        lines_after = get_newlines_count_after(node.span, self.contents)
        lines_before = get_newlines_count_before(node.span, self.contents)

        if node.span.end == len(self.contents) - 1:
            # This file only contains a resource comment.
            return

        if lines_after != 2:
            self.add_error(
                node,
                None,
                "RC02",
                "Resource comments (###) should be followed by one empty line.",
            )
            return

        if lines_before != 2:
            self.add_error(
                node,
                None,
                "RC03",
                "Resource comments (###) should have one empty line above them.",
            )
            return

    def visit_SelectExpression(self, node):
        # Log errors if variants are not supported
        if node.variants and "SY04" in self.config and self.config["SY04"]["disabled"]:
            self.add_error(node, None, "SY04", "Variants are not supported.")
        else:
            # We only want to visit the variant values, the identifiers in selectors
            # and keys are allowed to be free form.
            for variant in node.variants:
                self.visit(variant.value)
        if isinstance(node.selector, ast.FunctionReference):
            self.visit(node.selector)

        # Store the variable used for the SelectExpression, excluding functions
        # like PLATFORM()
        if (
            isinstance(node.selector, ast.VariableReference)
            and node.selector.id.name not in self.state["variables"]
        ):
            self.state["variables"].append(node.selector.id.name)

    def visit_Term(self, node):
        self.state["is_term"] = True
        # There must be at least one message or term between group comments.
        self.state["can_have_group_comment"] = True
        self.last_message_id = None
        self.last_term_id = node.id.name

        # Log errors if terms are not supported
        if "SY01" in self.config and self.config["SY01"]["disabled"]:
            self.add_error(node, node.id.name, "SY01", "Terms are not supported.")

        super().generic_visit(node)

        # Reset comment and variable references after reading the term, so
        # they're not carried over to the following message.
        self.state["comment"] = ""
        self.state["variables"] = []

    def visit_TermReference(self, node):
        # Log errors if term references are not supported
        if "SY03" in self.config and self.config["SY03"]["disabled"]:
            self.add_error(node, None, "SY03", "Terms are not supported.")

        # NOTE: do not reset comment/variable state here. A term reference
        # occurs mid-message, so resetting would drop variables collected before
        # it and break the VC01 check. State is reset in visit_Message instead.

    def visit_TextElement(self, node):
        html_stripper = MLStripper()
        html_stripper.feed(node.value)
        cleaned_str = html_stripper.get_data()

        # If part of a message, check for banned words
        message_id = self.last_message_id
        if message_id is not None and not self.exclude_message(
            "CO02", message_id, self.path
        ):
            found_banned_words = []
            for word, bannedword_re in self.banned_word_patterns:
                if bannedword_re.search(cleaned_str.lower()):
                    found_banned_words.append(word)
            if found_banned_words:
                self.add_error(
                    node,
                    message_id,
                    "CO02",
                    "Strings should not include banned words"
                    f" ({', '.join(found_banned_words)})",
                )

    def visit_VariableReference(self, node):
        # We don't recurse into variable references, the identifiers there are
        # allowed to be free form.

        if node.id.name not in self.state["variables"]:
            self.state["variables"].append(node.id.name)

        # Log errors if variable references are not supported
        if "SY06" in self.config and self.config["SY06"]["disabled"]:
            self.add_error(node, None, "SY06", "Variable references are not supported.")

    def add_error(self, node, message_id, rule, msg):
        (col, line) = self.span_to_line_and_col(node.span)

        file_path = os.path.relpath(self.path)
        message_id = message_id if message_id is not None else "-"
        error_msg = f"""
            File path: {file_path}
            Message ID: {message_id}
            Position: line {line} column {col}
            Error ({rule}): {msg}"""

        self.results.append(error_msg)

    def span_to_line_and_col(self, span):
        i = bisect.bisect_left(self.offsets_and_lines, (span.start, 0))
        if i > 0:
            col = span.start - self.offsets_and_lines[i - 1][0]
        else:
            col = 1 + span.start

        # Avoid issues when file doesn't have a new line at the end, and
        # the last string has attributes
        if i >= len(self.offsets_and_lines):
            i -= 1

        return (col, self.offsets_and_lines[i][1])


def get_offsets_and_lines(contents):
    """Return a list consisting of tuples of (offset, line).

    The Fluent AST contains spans of start and end offsets in the file.
    This function returns a list of offsets and line numbers so that errors
    can be reported using line and column.
    """
    line = 1
    result = []
    for m in re.finditer(r"\n", contents):
        result.append((m.start(), line))
        line += 1
    result.append((len(contents), line))
    return result


def get_newlines_count_after(span, contents):
    # Determine the number of newlines.
    count = 0
    for i in range(span.end, len(contents)):
        assert contents[i] != "\r", "This linter does not handle \\r characters."
        if contents[i] != "\n":
            break
        count += 1

    return count


def get_newlines_count_before(span, contents):
    # Determine the range of newline characters. Index 0 is intentionally
    # excluded: mid-file, one newline is the previous content line's terminator,
    # so a count of 2 means "one empty line before". At the start of the file
    # there is no preceding content line, and skipping index 0 keeps that case
    # consistent with the mid-file semantics.
    count = 0
    for i in range(span.start - 1, 0, -1):
        assert contents[i] != "\r", "This linter does not handle \\r characters."
        if contents[i] != "\n":
            break
        count += 1

    return count


def get_term_brand_names(pattern):
    """Return the brand names defined in a term's pattern.

    The pattern must be plain text, or a single select expression with
    plain-text variants. For any other structure, including references to
    other terms or nested select expressions, an empty list is returned.
    """

    def get_plain_text(pattern):
        elements = pattern.elements
        if len(elements) == 1 and isinstance(elements[0], ast.TextElement):
            return elements[0].value
        return None

    text = get_plain_text(pattern)
    if text is not None:
        return [text]

    elements = pattern.elements
    if not (
        len(elements) == 1
        and isinstance(elements[0], ast.Placeable)
        and isinstance(elements[0].expression, ast.SelectExpression)
    ):
        return []

    variants = [get_plain_text(v.value) for v in elements[0].expression.variants]
    if None in variants:
        return []
    return variants


def get_brand_names(brand_files):
    """Return the brand names defined as terms in a list of FTL files."""

    brands = set()
    for brand_file in brand_files:
        if not os.path.exists(brand_file):
            print(f"Brand file not found: {brand_file}")
            continue
        with open(brand_file, encoding="utf-8") as f:
            resource = parse(f.read())
        for entry in resource.body:
            if isinstance(entry, ast.Term):
                brands.update(get_term_brand_names(entry.value))

    return brands


def lint(file_paths, config_path):
    # Get list of FTL files
    files = {}
    total_files = 0
    for fp in file_paths:
        files[fp] = get_file_list(os.path.abspath(fp))
        total_files += len(files[fp])
    print(f"Files to analyze: {total_files}.")

    # Get config, including exclusions
    if config_path:
        config_file = config_path
    else:
        config_file = os.path.join(
            os.path.dirname(os.path.realpath(__file__)), "config.yml"
        )

    # Warn if a config file is provided but missing
    if config_path and not os.path.exists(config_file):
        print(f"Configuration file not found: {config_file}")

    if os.path.exists(config_file):
        with open(config_file) as f:
            config = list(yaml.safe_load_all(f))[0]
    else:
        config = {}

    # Get brand names from terms defined in brand files
    co01 = config.get("CO01") or {}
    if co01.get("enabled") and co01.get("brand_files"):
        brand_names = get_brand_names(co01["brand_files"])
    else:
        brand_names = set()

    results = []
    for root_folder, paths in files.items():
        for path in paths:
            # Ensure that the file has an empty line at the end
            with open(path, "r", encoding="utf-8") as f:
                file_content = f.readlines()
                if len(file_content) > 0:
                    last_line = file_content[-1]
                    if last_line == last_line.rstrip():
                        rel_path = os.path.relpath(path, root_folder)
                        error_msg = f"""
            File path: {rel_path}
            Error (MI02): Missing empty line at the end of the file"""
                        results.append(error_msg)

                # Reset position after reading the whole content and lint
                f.seek(0)
                contents = f.read()
                linter = Linter(
                    path,
                    root_folder,
                    config,
                    contents,
                    get_offsets_and_lines(contents),
                    brand_names,
                )
                linter.visit(parse(contents))
                results.extend(linter.results)

    return results


def get_file_list(path):
    """Get the list of supported files."""

    file_list = []
    for root, dirs, files in os.walk(path, followlinks=True):
        for file in files:
            if file.endswith(".ftl"):
                file_list.append(os.path.join(root, file))
    file_list.sort()

    return file_list


def main():
    # Read command line input parameters
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "files_paths",
        help="Path(s) to root folder with FTL files for reference locale (accept multiple values)",
        nargs="+",
    )
    parser.add_argument(
        "--config",
        help="Path to config file. If not provided, it will be searched in the same path of the script",
    )
    parser.add_argument(
        "--version",
        action="version",
        help="Only print the current version of the program",
        version="moz-fluent-linter version: " + version,
    )
    args = parser.parse_args()

    results = lint(args.files_paths, args.config)
    if results:
        for r in results:
            print(r)
        sys.exit(1)
    else:
        print("No errors found.")


if __name__ == "__main__":
    main()
