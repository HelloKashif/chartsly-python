import httpx
import pytest

from chartsly import Chartsly, ChartslyError, chart_url, image_url, og_url, sign, signed_image_url


def client(handler, **kw):
    c = Chartsly("cs_test", **kw)
    c._http = httpx.Client(transport=httpx.MockTransport(handler))
    return c


def test_sends_key_and_body():
    seen = {}

    def handler(req):
        seen["req"] = req
        return httpx.Response(201, json={"id": "rnd_1", "status": "done", "url": "https://x/y.png"})

    render = client(handler).renders.create(template="open-graph-image", modifications={"title": "Hi"})
    assert render["id"] == "rnd_1"
    assert seen["req"].headers["authorization"] == "Bearer cs_test"
    assert seen["req"].url == "https://chartsly.com/api/v1/renders"
    assert b'"title":"Hi"' in seen["req"].content.replace(b" ", b"")


def test_a_failed_render_rides_on_the_error():
    body = {"id": "rnd_2", "status": "failed", "error": {"code": "invalid_spec", "message": "no", "layer": "title"}}
    with pytest.raises(ChartslyError) as e:
        client(lambda r: httpx.Response(422, json=body)).renders.create(template="t")
    assert e.value.code == "invalid_spec" and e.value.layer == "title" and e.value.render["id"] == "rnd_2"


def test_retries_503_after_retry_after():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503, json={"error": {"code": "busy", "message": "busy"}}, headers={"retry-after": "0"}) if len(calls) == 1 else httpx.Response(200, json={"name": "A"})

    assert client(handler).account.get()["name"] == "A"
    assert len(calls) == 2


def test_lists_page_after_page():
    pages = {None: {"data": [{"id": "1"}, {"id": "2"}], "next": "c2"}, "c2": {"data": [{"id": "3"}]}}
    c = client(lambda r: httpx.Response(200, json=pages[r.url.params.get("cursor")]))
    assert [r["id"] for r in c.renders.all()] == ["1", "2", "3"]


def test_no_key_says_where_to_get_one(monkeypatch):
    monkeypatch.delenv("CHARTSLY_API_KEY", raising=False)
    with pytest.raises(ChartslyError, match="app/keys"):
        Chartsly().account.get()


def test_url_builders_match_the_typescript_ones():
    assert chart_url(["Q1", "Q2"], [[1, 2]], title="T") == "https://chartsly.com/api/chart?type=bar&labels=Q1%2CQ2&data1=1%2C2&title=T"
    assert image_url("rec_1", {"title": "Hi there"}, format="webp") == "https://chartsly.com/api/image/rec_1.webp?title=Hi+there"
    assert og_url("rec_1", "https://a.dev/x") == "https://chartsly.com/api/og?template=rec_1&url=https%3A%2F%2Fa.dev%2Fx"
    assert signed_image_url("rec_1", {"title": "Hi"}, "secret").endswith("?title=Hi&s=" + sign("title=Hi", "secret"))


def test_keyless_chart_draws_a_png():
    res = httpx.get(chart_url(["Jan", "Feb", "Mar"], [[3, 5, 4]], title="SDK smoke"))
    assert res.status_code == 200 and res.headers["content-type"].startswith("image/png")


def test_a_queued_render_is_waited_for():
    gets = []

    def handler(req):
        if req.method == "POST":
            return httpx.Response(202, json={"id": "rnd_q", "status": "queued"})
        gets.append(1)
        return httpx.Response(200, json={"id": "rnd_q", "status": "done" if len(gets) > 1 else "rendering", "url": "https://x/q.png"})

    c = client(handler, poll_interval=0)
    assert c.renders.create(template="t")["url"] == "https://x/q.png"
    assert len(gets) == 2
    assert c.renders.create(template="t", wait=False)["status"] == "queued"


def test_a_batch_is_waited_for_and_walked():
    def handler(req):
        if req.method == "POST":
            return httpx.Response(202, json={"id": "bat_1", "status": "running"})
        if req.url.params.get("cursor") == "p2":
            return httpx.Response(200, json={"id": "bat_1", "status": "done", "renders": [{"id": "r2"}]})
        return httpx.Response(200, json={"id": "bat_1", "status": "done", "done": 2, "renders": [{"id": "r1"}], "next": "p2"})

    c = client(handler, poll_interval=0)
    batch = c.batches.create(template="tpl_1", items=[{"modifications": {"title": "A"}}])
    assert c.batches.wait(batch["id"])["done"] == 2
    assert [r["id"] for r in c.batches.renders("bat_1")] == ["r1", "r2"]
