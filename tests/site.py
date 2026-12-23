"""In-memory fixture website served through httpx.MockTransport."""

from collections.abc import Callable

import httpx

FILLER = " ".join(["This sentence adds enough real text for content extraction."] * 4)


def page(title: str, body: str) -> str:
    return (
        f"<html><head><title>{title}</title></head><body>"
        f"<nav><a href='/'>Home</a> <a href='/docs/guide'>Guide</a></nav>"
        f"<main><h1>{title}</h1>{body}<p>{FILLER}</p></main>"
        f"<footer>Footer text</footer></body></html>"
    )


SITE: dict[str, str] = {
    "/": page("Home", "<p>Welcome. Read the <a href='/docs/guide'>guide</a>.</p>"),
    "/docs/guide": page("Guide", "<p>Installation guide content. Back <a href='/'>home</a>.</p>"),
}

Handler = Callable[[httpx.Request], httpx.Response]


def make_transport(
    pages: dict[str, str | Handler], log: list[str] | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        target = request.url.raw_path.decode()
        if log is not None:
            log.append(target)
        entry = pages.get(target)
        if entry is None:
            return httpx.Response(404, text="not found")
        if callable(entry):
            return entry(request)
        return httpx.Response(200, text=entry, headers={"content-type": "text/html; charset=utf-8"})

    return httpx.MockTransport(handler)
