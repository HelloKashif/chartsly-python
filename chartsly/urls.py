"""Addresses that draw without a call: a chart from data in the URL, a template by URL, a page's OG image."""
from __future__ import annotations

import hashlib
import hmac
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import quote_plus, urlencode

BASE = "https://chartsly.com/api"


def _qs(pairs: Sequence[tuple]) -> str:
    # quote_plus matches what a browser's URLSearchParams writes, so a signature made here
    # is over the same text that is sent.
    return urlencode(pairs, quote_via=quote_plus)


def chart_url(
    labels: Sequence[Any],
    series: Sequence[Sequence[Optional[float]]],
    *,
    type: str = "bar",
    title: Optional[str] = None,
    series_labels: Optional[Sequence[str]] = None,
    base_url: str = BASE,
    **options: Any,
) -> str:
    """A chart made from the data in its address. No account, no key.

    ``options`` are the chart URL's other members: ``format``, ``width``, ``height``, ``scale``,
    ``stacked``, ``horizontal``, ``theme``, ``colors``, ``prefix``, ``suffix``, ``decimals``, ``source``.
    """
    pairs: list = [("type", type), ("labels", ",".join(str(x) for x in labels))]
    for i, s in enumerate(series, 1):
        pairs.append((f"data{i}", ",".join("" if v is None else str(v) for v in s)))
    for i, name in enumerate(series_labels or [], 1):
        pairs.append((f"label{i}", name))
    if title is not None:
        pairs.append(("title", title))
    for k, v in options.items():
        if v is None or v is False:
            continue
        pairs.append((k, ",".join(v) if isinstance(v, (list, tuple)) else ("true" if v is True else str(v))))
    return f"{base_url.rstrip('/')}/chart?{_qs(pairs)}"


def image_url(
    template: str,
    layers: Optional[Mapping[str, Any]] = None,
    *,
    format: str = "png",
    base_url: str = BASE,
    signature: Optional[str] = None,
) -> str:
    """A template drawn by URL. Its URLs must be on in the template's Use it tab."""
    pairs = [(k, str(v).lower() if isinstance(v, bool) else str(v)) for k, v in (layers or {}).items()]
    if signature:
        pairs.append(("s", signature))
    qs = _qs(pairs)
    return f"{base_url.rstrip('/')}/image/{quote_plus(template)}.{format}" + (f"?{qs}" if qs else "")


def og_url(template: str, page_url: str, *, base_url: str = BASE, signature: Optional[str] = None) -> str:
    """The OG image of any page: its own title, description and icon on your template."""
    pairs = [("template", template), ("url", page_url)]
    if signature:
        pairs.append(("s", signature))
    return f"{base_url.rstrip('/')}/og?{_qs(pairs)}"


def sign(query: str, secret: str) -> str:
    """The ``s`` of a signed URL: HMAC-SHA256, in hex, of the query as sent without ``s``."""
    return hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()


def signed_image_url(template: str, layers: Mapping[str, Any], secret: str, **kw: Any) -> str:
    unsigned = image_url(template, layers, **kw)
    query = unsigned.partition("?")[2]
    return image_url(template, layers, signature=sign(query, secret), **kw)


def signed_og_url(template: str, page_url: str, secret: str, **kw: Any) -> str:
    query = og_url(template, page_url, **kw).partition("?")[2]
    return og_url(template, page_url, signature=sign(query, secret), **kw)
