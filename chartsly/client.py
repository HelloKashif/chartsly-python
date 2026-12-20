from __future__ import annotations

import os
import time
from typing import Any, AsyncIterator, Dict, Iterator, Optional

import httpx

DEFAULT_BASE = "https://chartsly.com/api"
Json = Dict[str, Any]


class ChartslyError(Exception):
    """What the API refused: its code, the field it names, and the page that explains it."""

    def __init__(self, status: int, body: Any):
        error = (body or {}).get("error") if isinstance(body, dict) else None
        error = error if isinstance(error, dict) else (body if isinstance(body, dict) else {})
        super().__init__(error.get("message") or f"Chartsly answered {status}")
        self.status = status
        self.code: str = error.get("code", "unknown")
        self.param: Optional[str] = error.get("param")
        self.layer: Optional[str] = error.get("layer")
        self.doc_url: Optional[str] = error.get("doc_url")
        #: The failed render, when a render is what failed (HTTP 422).
        self.render: Optional[Json] = body if isinstance(body, dict) and body.get("status") == "failed" else None


def _no_key() -> ChartslyError:
    return ChartslyError(401, {"error": {"code": "unauthenticated", "message": "Set CHARTSLY_API_KEY or pass api_key. Make a key at https://chartsly.com/app/keys."}})


def _wait(res: httpx.Response, attempt: int) -> float:
    try:
        return min(float(res.headers["retry-after"]), 30.0)
    except (KeyError, ValueError):
        return float(2 ** attempt)


def _clean(params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {k: v for k, v in (params or {}).items() if v is not None}


class _Base:
    def __init__(self, api_key: Optional[str], base_url: Optional[str], max_retries: int, timeout: float, poll_interval: float = 1.0):
        self.poll_interval = poll_interval
        self.api_key = api_key or os.environ.get("CHARTSLY_API_KEY") or os.environ.get("CHARTSLY_KEY")
        self.base_url = (base_url or os.environ.get("CHARTSLY_API_URL") or DEFAULT_BASE).rstrip("/")
        self.max_retries = max_retries
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        if not self.api_key:
            raise _no_key()
        return {"authorization": f"Bearer {self.api_key}", "accept": "application/json", "user-agent": "chartsly-python/0.1"}

    @staticmethod
    def _read(res: httpx.Response) -> Any:
        if res.status_code == 204:
            return None
        try:
            body = res.json() if res.content else None
        except ValueError:
            body = {"error": {"code": "invalid_response", "message": res.text[:200]}}
        if res.is_error:
            raise ChartslyError(res.status_code, body)
        return body


class Chartsly(_Base):
    """The Chartsly API. ``Chartsly()`` reads ``CHARTSLY_API_KEY``.

    >>> render = Chartsly().renders.create(template="open-graph-image", modifications={"title": "Hi"})
    >>> render["url"]
    """

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, max_retries: int = 2, timeout: float = 120.0, poll_interval: float = 1.0):
        super().__init__(api_key, base_url, max_retries, timeout, poll_interval)
        self._http = httpx.Client(timeout=timeout)
        self.account = _Account(self)
        self.renders = _Renders(self)
        self.batches = _Batches(self)
        self.charts = _Charts(self)
        self.templates = _Templates(self)
        self.collections = _Resource(self, "/v1/collections")
        self.fonts = _Fonts(self)
        self.webhooks = _Resource(self, "/v1/webhooks", update=False)

    def request(self, method: str, path: str, *, params: Optional[Dict[str, Any]] = None, json: Any = None, files: Any = None, data: Any = None) -> Any:
        """One call to the API. The resources are this with the paths filled in."""
        headers = self._headers()
        for attempt in range(self.max_retries + 1):
            res = self._http.request(method, self.base_url + path, params=_clean(params), json=json, files=files, data=data, headers=headers)
            if res.status_code in (429, 503) and attempt < self.max_retries:
                time.sleep(_wait(res, attempt))
                continue
            return self._read(res)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "Chartsly":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


class _Account:
    def __init__(self, c: Chartsly):
        self._c = c

    def get(self) -> Json:
        return self._c.request("GET", "/v1/account")


class _Resource:
    def __init__(self, c: Chartsly, path: str, update: bool = True):
        self._c, self._path = c, path
        if not update:
            self.update = None  # type: ignore[assignment]

    def list(self, **params: Any) -> Json:
        return self._c.request("GET", self._path, params=params)

    def all(self, **params: Any) -> Iterator[Json]:
        """Every item, page after page."""
        cursor = None
        while True:
            page = self.list(**params, **({"cursor": cursor} if cursor else {}))
            yield from page["data"]
            cursor = page.get("next")
            if not cursor:
                return

    def create(self, **body: Any) -> Json:
        return self._c.request("POST", self._path, json=body)

    def get(self, id: str) -> Json:
        return self._c.request("GET", f"{self._path}/{id}")

    def update(self, id: str, **patch: Any) -> Json:
        return self._c.request("PATCH", f"{self._path}/{id}", json=patch)

    def delete(self, id: str) -> None:
        self._c.request("DELETE", f"{self._path}/{id}")


class _Renders(_Resource):
    def __init__(self, c: Chartsly):
        super().__init__(c, "/v1/renders", update=False)

    def create(self, **body: Any) -> Json:  # type: ignore[override]
        """Draw a template with ``modifications``, or an inline ``chart``. Returns once the picture is ready, unless ``wait=False``."""
        render = super().create(**body)
        if body.get("wait") is False or render.get("status") in ("done", "failed"):
            return render
        return self.wait(render["id"])

    def wait(self, id: str) -> Json:
        """Ask for a render until it is done. A failed render raises ``ChartslyError`` with the render on ``.render``."""
        while True:
            render = self.get(id)
            if render.get("status") == "done":
                return render
            if render.get("status") == "failed":
                raise ChartslyError(422, render)
            time.sleep(self._c.poll_interval)

    def download(self, **body: Any) -> "tuple[Json, bytes]":
        """Draw, then fetch the picture's bytes: ``(render, bytes)``."""
        render = self.create(**body)
        res = self._c._http.get(render["url"])
        res.raise_for_status()
        return render, res.content


class _Batches:
    """One template rendered many times (up to 1,000 items) in the background."""

    def __init__(self, c: Chartsly):
        self._c = c

    def create(self, *, template: str, items: Any, **body: Any) -> Json:
        """Start a batch: ``items`` is a list of ``{"modifications": {...}, "metadata": ...}``. Answers at once."""
        return self._c.request("POST", "/v1/batches", json={"template": template, "items": items, **body})

    def get(self, id: str, *, cursor: Optional[str] = None) -> Json:
        """The batch's progress, and the page of its renders after ``cursor``."""
        return self._c.request("GET", f"/v1/batches/{id}", params={"cursor": cursor})

    def wait(self, id: str) -> Json:
        """Ask for a batch until its last render is done or failed."""
        while True:
            batch = self.get(id)
            if batch.get("status") == "done":
                return batch
            time.sleep(self._c.poll_interval)

    def renders(self, id: str) -> Iterator[Json]:
        """Every render of a batch, in the order its items were given."""
        cursor = None
        while True:
            batch = self.get(id, cursor=cursor)
            yield from batch.get("renders") or []
            cursor = batch.get("next")
            if not cursor:
                return


class _Charts(_Resource):
    def __init__(self, c: Chartsly):
        super().__init__(c, "/v1/charts")

    def set_data(self, id: str, *, data: Optional[str] = None, columns: Any = None, rows: Any = None, header: Optional[bool] = None) -> Json:
        """Replace a chart's data with CSV text (``data``) or ``columns`` and ``rows``."""
        body = {k: v for k, v in {"data": data, "columns": columns, "rows": rows, "header": header}.items() if v is not None}
        return self._c.request("PUT", f"/v1/charts/{id}/data", json=body)

    def duplicate(self, id: str) -> Json:
        return self._c.request("POST", f"/v1/charts/{id}/duplicate")

    def publish(self, id: str, *, slug: Optional[str] = None) -> Json:
        return self._c.request("POST", f"/v1/charts/{id}/publish", json=_clean({"slug": slug}))

    def unpublish(self, id: str) -> Json:
        return self._c.request("DELETE", f"/v1/charts/{id}/publish")


class _Templates(_Resource):
    def __init__(self, c: Chartsly):
        super().__init__(c, "/v1/templates")
        self.layers = _Layers(c)

    def duplicate(self, id: str) -> Json:
        return self._c.request("POST", f"/v1/templates/{id}/duplicate")

    def editor_link(self, id: str, *, expires_in: Optional[int] = None) -> Json:
        """A link that opens the template's editor for someone without an account."""
        return self._c.request("POST", f"/v1/templates/{id}/editor-links", json=_clean({"expires_in": expires_in}))


class _Layers:
    def __init__(self, c: Chartsly):
        self._c = c

    def list(self, template: str) -> Json:
        return self._c.request("GET", f"/v1/templates/{template}/layers")

    def get(self, template: str, layer: str) -> Json:
        return self._c.request("GET", f"/v1/templates/{template}/layers/{layer}")

    def create(self, template: str, **layer: Any) -> Json:
        return self._c.request("POST", f"/v1/templates/{template}/layers", json=layer)

    def update(self, template: str, layer: str, **patch: Any) -> Json:
        return self._c.request("PATCH", f"/v1/templates/{template}/layers/{layer}", json=patch)

    def delete(self, template: str, layer: str) -> None:
        self._c.request("DELETE", f"/v1/templates/{template}/layers/{layer}")

    def duplicate(self, template: str, layer: str) -> Json:
        return self._c.request("POST", f"/v1/templates/{template}/layers/{layer}/duplicate")

    def move(self, template: str, layer: str, *, parent: Optional[str] = None, index: Optional[int] = None) -> Json:
        return self._c.request("POST", f"/v1/templates/{template}/layers/{layer}/move", json=_clean({"parent": parent, "index": index}))


class _Fonts(_Resource):
    def __init__(self, c: Chartsly):
        super().__init__(c, "/v1/fonts", update=False)

    def upload(self, file: Any, *, licensed: bool, family: Optional[str] = None, filename: str = "font.ttf") -> Json:
        """Upload one face (bytes or a file object). ``licensed=True`` states you hold a licence to use it."""
        form = {"licensed": "true" if licensed else "false", **_clean({"family": family})}
        return self._c.request("POST", "/v1/fonts", files={"file": (filename, file)}, data=form)


class AsyncChartsly(_Base):
    """The same calls for ``asyncio``: ``await client.request(...)``, and ``await client.renders_create(...)``."""

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, max_retries: int = 2, timeout: float = 120.0):
        super().__init__(api_key, base_url, max_retries, timeout)
        self._http = httpx.AsyncClient(timeout=timeout)

    async def request(self, method: str, path: str, *, params: Optional[Dict[str, Any]] = None, json: Any = None) -> Any:
        import asyncio

        headers = self._headers()
        for attempt in range(self.max_retries + 1):
            res = await self._http.request(method, self.base_url + path, params=_clean(params), json=json, headers=headers)
            if res.status_code in (429, 503) and attempt < self.max_retries:
                await asyncio.sleep(_wait(res, attempt))
                continue
            return self._read(res)

    async def renders_create(self, **body: Any) -> Json:
        return await self.request("POST", "/v1/renders", json=body)

    async def renders_all(self, **params: Any) -> AsyncIterator[Json]:
        cursor = None
        while True:
            page = await self.request("GET", "/v1/renders", params={**params, "cursor": cursor})
            for item in page["data"]:
                yield item
            cursor = page.get("next")
            if not cursor:
                return

    async def aclose(self) -> None:
        await self._http.aclose()
