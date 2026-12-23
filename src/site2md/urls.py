"""URL normalization, crawl scope and URL-to-file mapping."""

import hashlib
import posixpath
import re
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid"}
NON_HTML_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp", ".tiff",
    ".zip", ".gz", ".tgz", ".tar", ".rar", ".7z", ".mp3", ".mp4", ".wav", ".avi", ".mov",
    ".webm", ".css", ".js", ".json", ".xml", ".txt", ".csv", ".doc", ".docx", ".xls",
    ".xlsx", ".ppt", ".pptx", ".exe", ".dmg", ".iso", ".woff", ".woff2", ".ttf", ".eot",
}  # fmt: skip
# Service paths injected by CDNs, never content (Cloudflare email protection, challenges).
UTILITY_PATH_PREFIXES = ("/cdn-cgi/",)
PAGE_EXTENSIONS = (".html", ".htm", ".php")
_INVALID_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')
_DEFAULT_PORTS = {"http": 80, "https": 443}
MAX_SEGMENT_BYTES = 180  # well under the usual 255-byte file name limit, leaving room for suffixes


# RFC 3986 sub-delims plus ":" and "@" are legal in a path; "%" is never safe after unquoting.
_PATH_SAFE = "/:@!$&'()*+,;="
_ENCODED_SLASH = re.compile("%2f", re.IGNORECASE)


def _canonical_path(path: str) -> str:
    """One spelling per path: decode, then re-encode, so "é" and "%C3%A9" become equal.

    An encoded slash (%2F) is kept encoded, because decoding it would change the path.
    """
    pieces = _ENCODED_SLASH.split(path)
    return "%2F".join(quote(unquote(piece), safe=_PATH_SAFE) for piece in pieces)


def _remove_dot_segments(path: str) -> str:
    """RFC 3986 section 5.2.4: "/a/./b/../c" becomes "/a/c"."""
    out: list[str] = []
    segments = path.split("/")
    for i, segment in enumerate(segments):
        last = i == len(segments) - 1
        if segment == ".":
            if last:
                out.append("")
        elif segment == "..":
            if len(out) > 1:
                out.pop()
            if last:
                out.append("")
        else:
            out.append(segment)
    return "/".join(out) if out and out[0] == "" else "/" + "/".join(out)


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
    path = _canonical_path(_remove_dot_segments(parts.path or "/"))
    return urlunsplit((scheme, host, path, _clean_query(parts.query), ""))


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
    """True when the URL clearly is not a web page: a file extension such as .pdf, or a CDN
    service path such as /cdn-cgi/."""
    path = urlsplit(url).path.lower()
    _, ext = posixpath.splitext(path)
    return ext in NON_HTML_EXTENSIONS or path.startswith(UTILITY_PATH_PREFIXES)


def _shorten(segment: str) -> str:
    """Cap a segment's UTF-8 size, keeping it unique with a hash of the full name."""
    if len(segment.encode()) <= MAX_SEGMENT_BYTES:
        return segment
    digest = hashlib.sha1(segment.encode()).hexdigest()[:8]
    head = segment.encode()[: MAX_SEGMENT_BYTES - 9].decode(errors="ignore")
    return f"{head}-{digest}"


def _safe_segment(raw: str) -> str:
    """Decode one path segment into a file name that cannot leave its folder."""
    segment = _INVALID_CHARS.sub("_", unquote(raw).replace("/", "_"))
    return "_" if segment in ("", ".", "..") else _shorten(segment)


def url_to_path(url: str) -> str:
    """Map a normalized URL to a relative POSIX file path: <host>/<path>.md."""
    parts = urlsplit(url)
    host = _INVALID_CHARS.sub("_", parts.netloc)
    segments = [_safe_segment(s) for s in parts.path.split("/")[1:]]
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
