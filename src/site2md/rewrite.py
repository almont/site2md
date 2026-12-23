"""Rewrite links in generated Markdown so internal pages point at local .md files."""

import posixpath
import re
from collections.abc import Callable
from urllib.parse import parse_qs, quote, urlsplit

# [text](target) or [text](target "title"), not images. Link text may hold escaped
# characters such as \[ and \]; bare targets may hold balanced parentheses, and targets
# inside <...> anything but angle brackets and newlines.
_LINK = re.compile(
    r"(?<!!)(\[(?:\\.|[^\]\\])*\]\()(<?)((?<=<)[^<>\n]+|(?:[^()\s<>]|\([^()\s<>]*\))+)(>?)"
    r'((?:\s+"[^"]*")?\))'
)


def link_targets(markdown: str) -> list[str]:
    """Targets of the (non-image) links in a Markdown text, without fragments."""
    return [match.group(3).partition("#")[0] for match in _LINK.finditer(markdown)]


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

    return _LINK.sub(replace, markdown)
