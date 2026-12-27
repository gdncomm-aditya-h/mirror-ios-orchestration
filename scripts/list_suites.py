#!/usr/bin/env python3
"""Print the names of the test suites declared at the top level of the given Swift files, one per line.

A suite is a struct/class/actor that carries @Suite (same line or the line above), subclasses XCTestCase, or contains
an @Test attribute or an XCTest `func test…()` method in its body (so classes with a custom XCTestCase base class are
found). Leading attributes (@MainActor, @Suite("x", .tags(.slow))) and access modifiers are allowed; helpers such as
`struct MockService` are not suites and are skipped. An `extension Foo { @Test … }` credits `Foo`, and every
top-level declaration (including extensions, enums and protocols) ends the body of the one before it.
"""
import re
import sys

# two levels of nested parentheses are allowed in attribute arguments: @Suite(.timeLimit(.minutes(1)))
_INNER = r"\((?:[^()\n]|\([^()\n]*\))*\)"
_ATTRS = r"((?:@[\w.]+(?:\((?:[^()\n]|" + _INNER + r")*\))?[ \t]+)*)"
_MODS = r"(?:(?:public|internal|open|final|private|fileprivate)[ \t]+)*"
DECL = re.compile(
	r"^" + _ATTRS + _MODS + r"(?P<kind>struct|class|actor|extension|enum|protocol)[ \t]+(?P<name>\w+)(?P<rest>[^\n{]*)", re.M)
TEST_BODY = re.compile(r"@Test\b|\bfunc[ \t]+test\w*[ \t]*\(")   # Swift Testing or XCTest test method


def suites(text):
	found = []
	decls = list(DECL.finditer(text))   # column 0 only: nested suites need a different -only-testing path
	for i, m in enumerate(decls):
		kind = m.group("kind")
		if kind in ("enum", "protocol"):
			continue   # only a boundary for the declaration before it
		body = text[m.end(): decls[i + 1].start() if i + 1 < len(decls) else len(text)]
		has_tests = TEST_BODY.search(body) is not None
		if kind == "extension":
			is_suite = has_tests   # tests added in an extension belong to the extended type
		else:
			prev = text[:m.start()].rstrip().rsplit("\n", 1)[-1].strip()
			is_suite = (
				"@Suite" in m.group(1)
				or (prev.startswith("@Suite") and not re.search(r"\b(?:struct|class|actor)\b", prev))   # attribute on its own line
				or "XCTestCase" in m.group("rest")
				or has_tests
			)
		name = m.group("name")
		if is_suite and name not in found:
			found.append(name)
	return found


if __name__ == "__main__":
	for path in sys.argv[1:]:
		try:
			with open(path, encoding="utf-8", errors="replace") as f:
				for name in suites(f.read()):
					print(name)
		except OSError:
			pass
