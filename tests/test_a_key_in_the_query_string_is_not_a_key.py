"""An API key is a header, never a query parameter.

``?key=`` and ``?api_key=`` were accepted on every authenticated route. A key in a URL lands
in browser history, chat link previews, ngrok's inspector, Cloudflare's edge logs and the
access log — none of which the scrubber sees. The portal carries its key in the fragment and
sends it as a header; nothing else ever used the query form.
"""

from __future__ import annotations

from fastapi import Request

from app.server.api.deps import _presented_key


def _request(query: bytes, headers: list[tuple[bytes, bytes]] = ()) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/health",
            "query_string": query,
            "headers": list(headers),
        }
    )


def test_the_query_string_is_ignored() -> None:
    assert _presented_key(_request(b"key=tgk_abc")) == ""
    assert _presented_key(_request(b"api_key=tgk_abc")) == ""


def test_the_two_headers_still_work() -> None:
    assert _presented_key(_request(b"", [(b"x-api-key", b"tgk_abc")])) == "tgk_abc"
    assert _presented_key(_request(b"", [(b"authorization", b"Bearer tgk_abc")])) == "tgk_abc"
