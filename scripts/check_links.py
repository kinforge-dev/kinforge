"""Check repository-local Markdown links without accessing the network."""

import html
import os
import re
import string
import unicodedata
from bisect import bisect_right
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

EXCLUDED = {
    ".git",
    "build",
    "dist",
    "reports",
    "htmlcov",
    ".venv",
    "venv",
    ".tox",
    ".nox",
    ".mypy_cache",
    ".pytest_cache",
    "__pycache__",
    "node_modules",
}
COMMENT = re.compile(r"<!--.*?-->")
BLOCKQUOTE = re.compile(r"(?: {0,3}>[ \t]?)+")
LIST_ITEM = re.compile(r"^( {0,3})(?:[-+*]|\d{1,9}[.)])[ \t]+")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)((?:(?!\n[ \t]*\n).)*?)(?<!`)\1(?!`)", re.S)
ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+|$)(.*)$")
SETEXT = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
RULE = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
ANCHOR = re.compile(r"""<a\b[^>]*?\s(?:name|id)\s*=\s*(["'])(.*?)\1""", re.I)
HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
ESCAPE = re.compile(r"\\([" + re.escape(string.punctuation) + r"])")
BRACKET = re.compile(r"\\[" + re.escape(string.punctuation) + r"]|[\[\]]")
REFERENCE = re.compile(
    r"^ {0,3}\[((?:\\.|[^\[\]\\])+?)\]:[ \t]*(?:\n[ \t]*)?(?=\S)", re.M
)
TITLE = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^)\\])*\))"""
INLINE_END = re.compile(rf"(?:\s+{TITLE})?\s*\)")
REFERENCE_END = re.compile(rf"(?:[ \t]+{TITLE})?[ \t]*(?=\n|$)")
LINE_ANCHOR = re.compile(r"L([1-9]\d*)(?:-L([1-9]\d*))?\Z")


def _mask(text: str) -> str:
    """Keep line numbers and offsets while hiding markup from a scan."""
    return re.sub(r"[^\n]", " ", text)


def _prose(text: str) -> str:
    """Keep Markdown content while removing comments and code blocks."""
    lines = []
    fence = ""
    in_comment = False
    list_indent = 0
    for raw in text.splitlines():
        if not fence:
            if in_comment:
                _, close, raw = raw.partition("-->")
                in_comment = not close
            raw = COMMENT.sub(lambda match: _mask(match[0]), raw)
            raw, opening, _ = raw.partition("<!--")
            in_comment = in_comment or bool(opening)
        line = BLOCKQUOTE.sub("", raw, count=1)
        item = LIST_ITEM.match(line)
        if item:
            list_indent = item.end()
        elif line.strip() and not fence and not line.startswith(" " * list_indent):
            list_indent = 0
        content = line[list_indent:] if line.startswith(" " * list_indent) else line
        marker = FENCE.match(content)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            lines.append("")
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
            lines.append("")
        elif content.startswith(("    ", "\t")):
            lines.append("")
        else:
            lines.append(line)
    return "\n".join(lines)


def _destination(text: str, start: int) -> tuple[str, int]:
    """Read an angle-delimited or balanced bare Markdown destination."""
    if text.startswith("<", start):
        end = start + 1
        while end < len(text) and text[end] not in "\n<>":
            if text[end] == "\\" and text[end + 1 : end + 2] in ("<", ">", "\\"):
                end += 1
            end += 1
        if text.startswith(">", end):
            return text[start + 1 : end], end + 1
        return "", start

    end, depth = start, 0
    while end < len(text):
        char = text[end]
        if char == "\\" and end + 1 < len(text) and text[end + 1] in string.punctuation:
            end += 2
            continue
        if char.isspace() or (char == ")" and depth == 0):
            break
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        end += 1
    return (text[start:end], end) if depth == 0 else ("", start)


def _inline_links(text: str, visible: str) -> Iterator[tuple[int, int, int, str]]:
    """Yield label offsets, link end and destination for inline links and images."""
    opens: list[int] = []
    resume = 0
    for token in BRACKET.finditer(visible):
        if token.start() < resume:
            continue
        if token[0] == "[":
            opens.append(token.start())
        elif token[0] == "]" and opens:
            start = opens.pop()
            close = token.end()
            if visible.startswith("(", close):
                begin = close + 1
                while begin < len(text) and text[begin].isspace():
                    begin += 1
                target, end = _destination(text, begin)
                tail = INLINE_END.match(text, end)
                if target and tail:
                    resume = tail.end()
                    yield start, close, resume, target


def _links(prose: str) -> Iterator[tuple[int, str]]:
    """Yield links and reference definitions with their original line numbers."""
    visible = CODE_SPAN.sub(lambda match: _mask(match[0]), prose)
    endings = [match.start() for match in re.finditer("\n", prose)]
    definitions = []
    for match in REFERENCE.finditer(visible):
        target, end = _destination(prose, match.end())
        if target and REFERENCE_END.match(prose, end):
            definitions.append((match.start(), end))
            yield bisect_right(endings, match.start()) + 1, target
    for start, end in reversed(definitions):
        visible = visible[:start] + _mask(visible[start:end]) + visible[end:]
    for start, _, _, target in _inline_links(prose, visible):
        yield bisect_right(endings, start) + 1, target


def _slug(heading: str) -> str:
    visible = CODE_SPAN.sub(lambda match: _mask(match[0]), heading)
    suffixes = {(close, end) for _, close, end, _ in _inline_links(heading, visible)}
    for close, end in sorted(suffixes, reverse=True):
        heading = heading[:close] + heading[end:]
    heading = re.sub(r"\[([^\[\]]*)\]\[[^\[\]]*\]", r"\1", heading)
    # Keep literal underscores in identifiers and code spans.
    heading = CODE_SPAN.sub(lambda m: m[2].replace("_", "&#95;"), heading)
    heading = re.sub(r"(?<!\w)(_+)(\S.*?\S|\S)\1(?!\w)", r"\2", heading)
    heading = html.unescape(ESCAPE.sub(r"\1", HTML_TAG.sub("", heading)))
    return "".join(
        "-" if char == " " else char
        for char in heading.strip().lower()
        if char in " _-" or unicodedata.category(char)[0] in "LMN"
    )


def _anchors(prose: str) -> set[str]:
    """Collect generated headings and explicit GitHub HTML anchors."""
    used: set[str] = set()
    paragraph: list[str] = []
    for line in prose.splitlines():
        heading = ATX_HEADING.match(line)
        if heading:
            text = re.sub(r"(?:^|[ \t]+)#+[ \t]*$", "", heading[1])
        elif paragraph and SETEXT.fullmatch(line):
            text = " ".join(paragraph)
        else:
            if line.strip() and not RULE.fullmatch(line) and not LIST_ITEM.match(line):
                paragraph.append(line.strip())
            else:
                paragraph.clear()
            continue
        paragraph.clear()
        base = slug = _slug(text)
        suffix = 0
        while slug in used:
            suffix += 1
            slug = f"{base}-{suffix}"
        used.add(slug)
    visible = CODE_SPAN.sub(lambda match: _mask(match[0]), prose)
    return used | {html.unescape(match[2]) for match in ANCHOR.finditer(visible)}


def _markdown(root: Path) -> Iterator[Path]:
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs if d not in EXCLUDED and not d.endswith(".egg-info")
        )
        for name in sorted(files):
            if name.lower().endswith(".md"):
                yield Path(directory) / name


def _fragment_exists(
    target: Path, fragment: str, anchors: dict[Path, set[str]]
) -> bool:
    if target in anchors and fragment in anchors[target]:
        return True
    # GitHub also supports file line links, including ranges such as #L10-L12.
    lines = LINE_ANCHOR.fullmatch(fragment)
    if not lines or not target.is_file():
        return False
    start, end = int(lines[1]), int(lines[2] or lines[1])
    return start <= end <= len(target.read_bytes().splitlines())


def broken_links(root: Path) -> list[str]:
    """Report each unresolved local destination as a file and line diagnostic."""
    root = root.resolve()
    documents = {
        path: _prose(path.read_text(encoding="utf-8")) for path in _markdown(root)
    }
    anchors = {path: _anchors(prose) for path, prose in documents.items()}
    failures = []
    for source, prose in documents.items():
        for line, destination in sorted(_links(prose)):
            try:
                link = urlsplit(html.unescape(ESCAPE.sub(r"\1", destination)))
            except ValueError:
                failures.append(
                    f"{source.relative_to(root)}:{line}: invalid link {destination!r}"
                )
                continue
            if link.scheme or link.netloc or destination.startswith("//"):
                continue
            path = unquote(link.path)
            parent = root if path.startswith("/") else source.parent
            try:
                target = (parent / path.lstrip("/")).resolve() if path else source
            except (OSError, RuntimeError, ValueError):
                failures.append(
                    f"{source.relative_to(root)}:{line}: invalid target {destination!r}"
                )
                continue
            if not target.is_relative_to(root) or not target.exists():
                reason = "missing repository target"
            elif link.fragment and not _fragment_exists(
                target, unquote(link.fragment), anchors
            ):
                reason = "missing anchor"
            else:
                continue
            failures.append(
                f"{source.relative_to(root)}:{line}: {reason} in {destination!r}"
            )
    return failures


def main() -> int:
    """Check the repository containing this script."""
    failures = broken_links(Path(__file__).resolve().parents[1])
    for failure in failures:
        print(failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
