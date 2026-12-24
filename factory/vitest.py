"""Finds Vitest tests in TypeScript and JavaScript files, without Node.

Only the parts needed to compare tests: a scanner that knows strings, comments,
templates, regular expressions and brackets, and a search for `it(...)` and
`test(...)` calls. A file it cannot read raises Unreadable, and the guardrails
then block the change instead of missing something.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# The files Vitest runs by default.
TEST_FILE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")

_OPEN = {"(": ")", "[": "]", "{": "}"}
_WORD = re.compile(r"[\w$]+")
_REGEX = re.compile(r"/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
# After one of these words a slash starts a regular expression, not a division.
_BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "do", "else", "void", "delete", "throw", "new", "await", "yield"}

_CALL = re.compile(r"(?<![\w$.])(?:it|test)\b")
_DISABLED = re.compile(
    r"\.\s*(?P<a>skip|only|todo|skipIf|runIf|fails)\b"  # it.skip(...), context.skip()
    r"|[{,]\s*(?P<b>skip|only|todo|skipIf|runIf|fails)\s*(?:[,}]|:(?!\s*\d))"  # { skip: true }, ({ skip }) =>
    r"|(?<![\w$.])(?P<c>it|test|describe|suite)\s*\["  # it["skip"](...)
)


class Unreadable(ValueError):
    """The scanner does not understand the file."""


@dataclass
class _Scan:
    code: str  # the text with strings and comments blanked, same length
    clean: str  # the text with only comments blanked, same length
    literals: dict[int, int]  # start -> end of every string and template
    brackets: dict[int, int]  # position of every opening bracket -> its closing one


def _scan(text: str) -> _Scan:
    code, clean = list(text), list(text)
    literals: dict[int, int] = {}
    brackets: dict[int, int] = {}
    stack: list[tuple[str, int]] = []  # open brackets, and "`" for open templates
    last = ""  # the last word or symbol, to tell a regular expression from a division
    i = 0

    def blank(target: list[str], start: int, end: int) -> None:
        for k in range(start, end):
            if target[k] != "\n":
                target[k] = " "

    def template(k: int) -> int:
        """Read template text up to its end or the next `${`. Returns the next position."""
        start = k
        while k < len(text):
            if text[k] == "\\":
                k += 2
            elif text[k] == "`":
                blank(code, start, k)
                _, opened = stack.pop()
                literals[opened] = k + 1
                return k + 1
            elif text.startswith("${", k):
                blank(code, start, k + 1)
                stack.append(("${", k + 1))
                return k + 2
            else:
                k += 1
        raise Unreadable("a template is not closed")

    while i < len(text):
        char = text[i]
        if char.isspace():
            i += 1
            continue
        if text.startswith(("//", "/*"), i):
            end = text.find("\n" if text[i + 1] == "/" else "*/", i + 2)
            if end < 0 and text[i + 1] == "*":
                raise Unreadable("a comment is not closed")
            end = len(text) if end < 0 else end + (2 if text[i + 1] == "*" else 0)
            blank(code, i, end)
            blank(clean, i, end)
            i = end
            continue
        if char in "'\"":
            match = re.compile(rf"{char}(?:\\[\s\S]|[^{char}\\\n])*{char}").match(text, i)
            if not match:
                raise Unreadable("a string is not closed")
            blank(code, i + 1, match.end() - 1)
            literals[i] = match.end()
            i, last = match.end(), char
            continue
        if char == "`":
            stack.append(("`", i))
            i, last = template(i + 1), "("
            if not stack or stack[-1][0] != "${":
                last = "`"
            elif text[i - 1] == "`":
                last = "`"
            continue
        if char == "/" and (not last or last in _BEFORE_REGEX or last in "(,=:[!&|?{};+-*%~^<>"):
            match = _REGEX.match(text, i)
            if match:
                blank(code, i, match.end())
                i, last = match.end(), "`"
                continue
        if char in _OPEN:
            stack.append((char, i))
        elif char in ")]}":
            if not stack:
                raise Unreadable("a bracket is closed but not opened")
            opened, start = stack.pop()
            if opened == "${" and char == "}":
                i = template(i + 1)
                last = "`" if text[i - 1] == "`" else "("
                continue
            if _OPEN.get(opened) != char:
                raise Unreadable("brackets do not match")
            brackets[start] = i
        word = _WORD.match(text, i)
        last = word[0] if word else char
        i = word.end() if word else i + 1
    if stack:
        raise Unreadable("a bracket or template is not closed")
    return _Scan("".join(code), "".join(clean), literals, brackets)


def _skip_space(code: str, i: int) -> int:
    while i < len(code) and code[i].isspace():
        i += 1
    return i


def _call(scan: _Scan, i: int) -> tuple[int, int] | None:
    """The brackets of the call that defines a test, given the position after `it` or `test`.

    Steps over modifiers: `it.skip(`, `it.each<T>([...])(`, "it.each`table`(".
    """
    code, last_name = scan.code, ""
    while True:
        i = _skip_space(code, i)
        if i >= len(code):
            return None
        if code[i] == ".":
            name = _WORD.match(code, _skip_space(code, i + 1))
            if not name:
                return None
            last_name, i = name[0], name.end()
        elif code[i] == "<" and last_name:  # type arguments
            depth = 0
            while i < len(code):
                if code[i] == "<":
                    depth += 1
                elif code[i] == ">" and code[i - 1] != "=":
                    depth -= 1
                i += 1
                if not depth:
                    break
        elif code[i] == "[":  # it["skip"](
            i, last_name = scan.brackets[i] + 1, ""
        elif code[i] == "`" and last_name in ("each", "for"):
            i, last_name = scan.literals[i], ""
        elif code[i] == "(":
            end = scan.brackets[i]
            if last_name == "extend":
                return None  # creates a new test function, does not define a test
            if last_name in ("each", "for", "skipIf", "runIf"):
                i, last_name = end + 1, ""
                continue
            return i, end
        else:
            return None


def _title(scan: _Scan, start: int, end: int) -> str:
    """The first argument of a call: the text of a string, or the code of anything else."""
    start = _skip_space(scan.code, start + 1)
    i = start
    while i < end and scan.code[i] != ",":
        i = scan.literals.get(i) or (scan.brackets[i] + 1 if i in scan.brackets else i + 1)
    title = scan.clean[start:i].strip()
    if title and scan.literals.get(start) == start + len(title):
        title = re.sub(r"\\(['\"`])", r"\1", title[1:-1])
    return " ".join(title.split())


def find_tests(text: str) -> tuple[dict[str, str], str]:
    """({title: source} of every test, all other code without comments).

    Titles used more than once get a number: "title", "title #2".
    """
    scan = _scan(text)
    tests: dict[str, str] = {}
    other, position = [], 0
    for match in _CALL.finditer(scan.code):
        if match.start() < position:
            continue  # inside the previous test
        call = _call(scan, match.end())
        if not call:
            continue
        base = title = _title(scan, *call)
        number = 1
        while title in tests:
            number += 1
            title = f"{base} #{number}"
        tests[title] = text[match.start():call[1] + 1]
        other.append(scan.clean[position:match.start()])
        position = call[1] + 1
    other.append(scan.clean[position:])
    # Moving or adding tests leaves only separators behind: those are not changes.
    lines = (" ".join(line.split()) for part in other for line in part.splitlines())
    return tests, "\n".join(line for line in lines if line.strip(" ;"))


def find_disabled(text: str) -> list[tuple[int, str, str]]:
    """(line number, line, modifier) wherever tests are skipped, focused or left to do."""
    code, lines = _scan(text).code, text.splitlines()
    found = []
    for match in _DISABLED.finditer(code):
        name = match["a"] or match["b"] or f"{match['c']}[...]"
        number = code.count("\n", 0, match.end() - 1) + 1
        found.append((number, lines[number - 1].strip(), name))
    return found
