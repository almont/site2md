"""Rewrite links in generated Markdown so internal pages point at local .md files."""

import posixpath
import re
from collections.abc import Callable
from urllib.parse import quote, urlsplit

# [text](target) or [text](target "title"), not images; targets may hold balanced parentheses.
_LINK = re.compile(
    r'(?<!!)(\[[^\]]*\]\()(<?)((?:[^()\s<>]|\([^()\s<>]*\))+)(>?)((?:\s+"[^"]*")?\))'
)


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
        target = match.group(3)
        path = local_path(target)
        if path is None:
            return match.group(0)
        relative = quote(posixpath.relpath(path, current_dir or "."), safe="/")
        fragment = urlsplit(target).fragment
        if fragment:
            relative += "#" + fragment
        return f"{match.group(1)}{relative}{match.group(5)}"

    return _LINK.sub(replace, markdown)
