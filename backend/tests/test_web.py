import pytest

HTML = """<html><head><title>Solar Guide</title></head><body>
<nav><a href="/home">Home</a></nav>
<article>
<h1>Solar battery buying guide</h1>
<p>Home solar batteries store excess energy from rooftop panels so it can be used at night.
Lithium iron phosphate batteries last longer than older chemistries and are safer.
Most homes need between 10 and 15 kWh of storage to cover evening demand.</p>
<h2>Price comparison</h2>
<table><tr><th>Model</th><th>Capacity</th><th>Price</th></tr>
<tr><td>PowerCell 10</td><td>10 kWh</td><td>$6,500</td></tr>
<tr><td>SunVault 13</td><td>13.5 kWh</td><td>$8,900</td></tr></table>
<p>Read the <a href="https://example.org/safety">battery safety standard</a> before installing.</p>
</article><footer><a href="https://example.org/privacy">Privacy</a></footer></body></html>"""


def test_parse_html_extracts_tables_links_text(tmp_data):
    from app.ingest.web import parse_html

    p = parse_html(HTML, "https://example.org/guide", "webdoc1")
    kinds = [i.kind for i in p.items]
    assert p.title in ("Solar Guide", "Solar battery buying guide")
    assert "text" in kinds
    table = next(i for i in p.items if i.kind == "table")
    assert "SunVault 13" in table.content and "Price comparison" in table.text
    links = [i for i in p.items if i.kind == "link"]
    assert [link.content for link in links] == ["https://example.org/safety"]  # nav/footer links dropped


@pytest.mark.parametrize("url", ["http://localhost/x", "http://10.0.0.5/", "file:///etc/passwd", "ftp://x.org"])
def test_check_url_blocks_private(tmp_data, url):
    from app.ingest.web import UnsafeURL, check_url

    with pytest.raises(UnsafeURL):
        check_url(url)
