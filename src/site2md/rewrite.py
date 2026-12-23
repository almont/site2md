"""Rewrite links in generated Markdown so internal pages point at local .md files."""

import posixpath
import re
from collections.abc import Callable
from urllib.parse import parse_qs, quote, urlsplit

# [text](target) or [text](target "title"), not images. Link text may hold escaped
# characters such as \[ and \], and one level of brackets, as in [![alt](img)](target).
# Bare targets may hold balanced parentheses; targets inside <...> anything but angle
# brackets and newlines.
_LINK = re.compile(
    r"(?<!!)(\[(?:\\.|[^\[\]\\]|\[(?:\\.|[^\]\\])*\])*\]\()"  # [text](
    r"(<?)((?<=<)[^<>\n]+|(?:[^()\s<>]|\([^()\s<>]*\))+)(>?)"  # target
    r'((?:\s+"[^"]*")?\))'  # optional title, )
)


# Fenced code blocks and inline code spans: links inside them are left alone.
_CODE = re.compile(r"(^(```|~~~).*?^\2[^\n]*$|`[^`\n]+`)", re.MULTILINE | re.DOTALL)


def _prose(markdown: str) -> list[str]:
    """The parts of a Markdown text outside code."""
    return _CODE.sub("\0", markdown).split("\0")


def link_targets(markdown: str) -> list[str]:
    """Targets of the (non-image) links in a Markdown text, without fragments."""
    return [
        match.group(3).partition("#")[0]
        for part in _prose(markdown)
        for match in _LINK.finditer(part)
    ]


def rewrite_links(
    markdown: str,
    current_path: str,
    local_path: Callable[[str], str | None],
) -> str:
    """Replace each link whose target has a local file with a relative path to it.

    `local_path(url)` returns the target's file path (relative to the output root) or None.
    """
    current_dir = posixpath.dirname(current_path)

    def replace(match: re.Match[str]) -> str:
        target, _, fragment = match.group(3).partition("#")
        if parse_qs(urlsplit(target).query).get("redlink") == ["1"]:
            return match.group(1)[1:-2]  # MediaWiki link to a missing page: keep the text
        path = local_path(target)
        if path is None:
            return match.group(0)
        if path == current_path and fragment:  # same page: a bare anchor
            return f"{match.group(1)}#{fragment}{match.group(5)}"
        relative = quote(posixpath.relpath(path, current_dir or "."), safe="/")
        if fragment:
            relative += "#" + fragment
        return f"{match.group(1)}{relative}{match.group(5)}"

    pieces = []
    position = 0
    for code in _CODE.finditer(markdown):
        pieces.append(_LINK.sub(replace, markdown[position : code.start()]))
        pieces.append(code.group(0))
        position = code.end()
    pieces.append(_LINK.sub(replace, markdown[position:]))
    return "".join(pieces)
