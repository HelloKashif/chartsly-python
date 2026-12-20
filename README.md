# chartsly

Charts and on-brand images from your data, in one call. The official [Chartsly](https://chartsly.com) client for Python 3.9+, sync and async. Free, with 10,000 renders a month.

```sh
pip install chartsly
```

## Make an image

```python
from chartsly import Chartsly

chartsly = Chartsly()  # reads CHARTSLY_API_KEY

render = chartsly.renders.create(
    template="open-graph-image",  # a starter, or one of your templates
    modifications={"title": {"text": "Launch week", "color": "#fde047"}, "author": "The Chartsly team"},
)
print(render["url"])  # the finished PNG
```

`renders.create` returns once the picture is ready. With `wait=False` it answers at once with the render queued; `renders.wait(id)` waits for it later.

Get a key at [chartsly.com/app/keys](https://chartsly.com/app/keys). `renders.download(...)` gives `(render, bytes)`.

## Make a chart

```python
render, png = chartsly.renders.download(
    chart={"type": "bar", "columns": ["Month", "Signups"], "rows": [["Jan", 120], ["Feb", 180], ["Mar", 260]], "title": "Signups"},
)
open("signups.png", "wb").write(png)
```

Save a chart, publish it as a live embed, then send it new numbers:

```python
chart = chartsly.charts.create(name="Signups", type="line", columns=["Month", "Signups"], rows=[["Jan", 120]])
chartsly.charts.publish(chart["id"])
chartsly.charts.set_data(chart["id"], data="Month,Signups\nJan,120\nFeb,180")
```

## Addresses, no key

```python
from chartsly import chart_url, image_url, og_url, signed_image_url

chart_url(["Q1", "Q2", "Q3"], [[4, 6, 5]], title="Revenue")        # a chart in an <img>
image_url("rec_01…", {"title": "Hello"}, format="webp")             # a template by URL
og_url("rec_01…", "https://example.com/blog/post")                  # that page's own OG image
signed_image_url("rec_01…", {"title": "Hi"}, secret)                # for a template whose URLs are signed
```

## What it covers

`account`, `renders` (with `wait`), `batches`, `charts`, `templates` (with `layers`), `collections`, `fonts` and `webhooks`, with the API's own field names. For a call without a helper, `chartsly.request("GET", "/v1/…")`. `AsyncChartsly` makes the same calls under `asyncio`.

Failures raise `ChartslyError` with `status`, `code`, `param`, `layer` and `doc_url`; a failed render is on `error.render`. A 429 or 503 is retried after its `Retry-After`.

## Many images at once

```python
batch = chartsly.batches.create(template="tpl_…", items=[{"modifications": {"title": "Welcome, Ada"}}, {"modifications": {"title": "Welcome, Grace"}}])
chartsly.batches.wait(batch["id"])
for render in chartsly.batches.renders(batch["id"]):
    print(render["url"])
```

Docs: [chartsly.com/docs/sdks](https://chartsly.com/docs/sdks) · JavaScript: [chartsly-js](https://github.com/HelloKashif/chartsly-js) · Go: [chartsly-go](https://github.com/HelloKashif/chartsly-go) · Command line: [chartsly-cli](https://github.com/HelloKashif/chartsly-cli)

MIT licensed.
