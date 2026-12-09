import io
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def tmp_data(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    os.environ["DATA_DIR"] = str(d)
    os.environ.setdefault("EMBED_BACKEND", "hash")
    if os.environ["EMBED_BACKEND"] == "hash":
        os.environ["RERANKER_MODEL"] = ""
    os.environ["ADMIN_API_KEY"] = "test-admin"
    os.environ["CAPTION_IMAGES"] = "false"
    return d


def make_pdf(path: Path) -> Path:
    """A small report with text, a table, a raster image, a vector bar chart and a link."""
    import pymupdf
    from PIL import Image, ImageDraw

    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 72), "Acme Corp Annual Report 2025", fontsize=18)
    body = (
        "Acme Corp revenue grew 24 percent in 2025, reaching 5.2 million dollars. "
        "Growth was driven by the solar battery product line, which doubled its sales. "
        "The company opened two new factories in Lisbon and Austin."
    )
    p.insert_textbox(pymupdf.Rect(72, 90, 520, 170), body, fontsize=11)
    # table
    rows = [["Region", "Revenue", "Growth"], ["Europe", "2.1M", "18%"], ["Americas", "2.4M", "31%"], ["Asia", "0.7M", "20%"]]
    y = 200
    p.insert_text((72, y - 10), "Table 1: Revenue by region", fontsize=10)
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(72 + c * 120, y + r * 20, 192 + c * 120, y + 20 + r * 20)
            p.draw_rect(rect, color=(0, 0, 0), width=0.7)
            p.insert_textbox(rect + (4, 3, 0, 0), cell, fontsize=10)
    # link
    p.insert_text((72, 320), "Investor relations: https://example.com/investors", fontsize=10)
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 310, 400, 324), "uri": "https://example.com/investors"})

    p2 = doc.new_page()
    p2.insert_text((72, 72), "Product performance", fontsize=16)
    # vector bar chart
    p2.insert_text((72, 110), "Figure 1: Quarterly sales of solar batteries (units)", fontsize=10)
    base = 330
    p2.draw_line((90, base), (460, base), color=(0, 0, 0))
    p2.draw_line((90, 130), (90, base), color=(0, 0, 0))
    for i, h in enumerate([60, 110, 150, 190]):
        r = pymupdf.Rect(110 + i * 85, base - h, 160 + i * 85, base)
        p2.draw_rect(r, color=(0.2, 0.3, 0.8), fill=(0.2, 0.3, 0.8))
        p2.insert_text((115 + i * 85, base + 14), f"Q{i + 1}", fontsize=9)
    # raster image (photo-like)
    img = Image.new("RGB", (400, 260), (40, 140, 60))
    ImageDraw.Draw(img).ellipse((120, 60, 280, 200), fill=(250, 220, 40))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    p2.insert_image(pymupdf.Rect(72, 400, 372, 595), stream=buf.getvalue())
    p2.insert_text((72, 612), "Figure 2: The new Lisbon factory with its solar roof", fontsize=10)
    doc.save(path)
    return path


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory):
    return make_pdf(tmp_path_factory.mktemp("pdf") / "acme_report.pdf")


@pytest.fixture(scope="session")
def client(tmp_data):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        c.headers["X-API-Key"] = "test-admin"
        yield c


def wait_job(client, job_id, timeout=120):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.2)
    raise TimeoutError(job_id)
