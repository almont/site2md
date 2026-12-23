"""URL normalization, crawl scope and URL-to-file mapping."""

import hashlib
import posixpath
import re
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid"}
NON_HTML_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp", ".tiff",
    ".zip", ".gz", ".tgz", ".tar", ".rar", ".7z", ".mp3", ".mp4", ".wav", ".avi", ".mov",
    ".webm", ".css", ".js", ".json", ".xml", ".txt", ".csv", ".doc", ".docx", ".xls",
    ".xlsx", ".ppt", ".pptx", ".exe", ".dmg", ".iso", ".woff", ".woff2", ".ttf", ".eot",
}  # fmt: skip
PAGE_EXTENSIONS = (".html", ".htm", ".php")
_INVALID_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _clean_query(query: str) -> str:
    pairs = [
        (key, value)
        for key, value in parse_qsl(query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    return urlencode(sorted(pairs))


def normalize(raw: str, base: str | None = None) -> str | None:
    """Return the normalized absolute URL, or None if it is not an http(s) URL."""
    try:
        parts = urlsplit(urljoin(base, raw.strip()) if base else raw.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    host = parts.hostname.lower()
    if port and port != _DEFAULT_PORTS[scheme]:
        host = f"{host}:{port}"
    return urlunsplit((scheme, host, parts.path or "/", _clean_query(parts.query), ""))


class Scope:
    """Pages on the start URL's exact host; http and https count as the same page."""

    def __init__(self, start_url: str) -> None:
        normalized = normalize(start_url)
        if normalized is None:
            raise ValueError(f"not an http(s) URL: {start_url}")
        self.start_url = normalized
        parts = urlsplit(normalized)
        self.scheme = parts.scheme
        self.host = parts.netloc

    def normalize(self, raw: str, base: str | None = None) -> str | None:
        """Normalize a URL; in-scope URLs get the start URL's scheme."""
        url = normalize(raw, base)
        if url is None:
            return None
        parts = urlsplit(url)
        if parts.netloc == self.host and parts.scheme != self.scheme:
            url = urlunsplit((self.scheme, *parts[1:]))
        return url

    def contains(self, url: str) -> bool:
        return urlsplit(url).netloc == self.host


def is_non_html(url: str) -> bool:
    """True when the URL path has an extension that clearly is not a web page."""
    _, ext = posixpath.splitext(urlsplit(url).path.lower())
    return ext in NON_HTML_EXTENSIONS


def url_to_path(url: str) -> str:
    """Map a normalized URL to a relative POSIX file path: <host>/<path>.md."""
    parts = urlsplit(url)
    host = _INVALID_CHARS.sub("_", parts.netloc)
    segments = [_INVALID_CHARS.sub("_", unquote(s)) for s in parts.path.split("/")]
    segments = [s if s not in ("", ".", "..") else "_" for s in segments[1:]]
    if not segments or parts.path.endswith("/"):
        segments = [*segments[:-1], "index"] if segments else ["index"]
    name = segments[-1]
    for ext in PAGE_EXTENSIONS:
        if name.lower().endswith(ext) and len(name) > len(ext):
            name = name[: -len(ext)]
            break
    if parts.query:
        name += "__q-" + hashlib.sha1(parts.query.encode()).hexdigest()[:8]
    segments[-1] = name + ".md"
    return "/".join([host, *segments])
