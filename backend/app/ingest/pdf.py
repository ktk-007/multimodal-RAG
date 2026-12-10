"""PDF (and EPUB/XPS/MOBI) parsing with PyMuPDF: text, tables, raster images,
vector charts and hyperlinks, all with page numbers and positions."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pymupdf

from ..config import get_settings
from ..store import Item
from .common import (
    FIG_CAPTION_RE,
    TABLE_CAPTION_RE,
    URL_RE,
    Parsed,
    chunk_text,
    clean,
    new_id,
    table_to_html,
    table_to_markdown,
)

log = logging.getLogger(__name__)
FIG_DPI = 150


def _bbox(r: pymupdf.Rect) -> str:
    return ",".join(f"{v:.1f}" for v in (r.x0, r.y0, r.x1, r.y1))


def _overlap(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    inter = a & b
    if inter.is_empty:
        return 0.0
    return inter.get_area() / max(1.0, min(a.get_area(), b.get_area()))


def _caption_and_context(blocks, rect: pymupdf.Rect, pattern) -> tuple[str, str]:
    """Find a caption ("Figure 3: ...") near rect, plus nearby text as context."""
    caption, best = "", 1e9
    near: list[tuple[float, str]] = []
    for b in blocks:
        br = pymupdf.Rect(b[:4])
        text = clean(b[4])
        if not text or _overlap(br, rect) > 0.5:
            continue
        horizontally = br.x1 > rect.x0 - 20 and br.x0 < rect.x1 + 20
        if not horizontally:
            continue
        dist = br.y0 - rect.y1 if br.y0 >= rect.y1 else rect.y0 - br.y1
        if dist < 0:
            dist = 0
        if pattern.match(text) and dist < 80 and dist < best:
            caption, best = text, dist
        if dist < 160:
            near.append((dist, text))
    near.sort()
    context = " ".join(t for _, t in near[:3] if t != caption)
    return caption[:500], context[:700]


def _figure_regions(page: pymupdf.Page, table_rects: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """Vector graphics clusters big enough to be charts or diagrams."""
    try:
        clusters = page.cluster_drawings()
    except Exception:  # noqa: BLE001
        return []
    pw, ph = page.rect.width, page.rect.height
    out = []
    for r in clusters:
        r = pymupdf.Rect(r)
        if r.width < pw * 0.2 or r.height < 60 or r.height > ph * 0.95:
            continue
        if any(_overlap(r, t) > 0.4 for t in table_rects):
            continue
        # Skip thin rules/frames: real charts contain several drawing paths.
        out.append(r + (-18, -14, 18, 22))  # include axis labels / legends
    # merge overlapping clusters
    merged: list[pymupdf.Rect] = []
    for r in out:
        for m in merged:
            if _overlap(r, m) > 0.2:
                m |= r
                break
        else:
            merged.append(r)
    return merged


def parse_pdf(path: Path, doc_id: str, title_hint: str) -> Parsed:
    s = get_settings()
    asset_dir = s.assets_dir / doc_id
    asset_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(path)
    title = (doc.metadata or {}).get("title") or ""
    if len(title.strip()) < 3 or title.lower().startswith(("microsoft", "untitled")):
        title = title_hint
    parsed = Parsed(title=title.strip(), source_type="pdf", pages=doc.page_count)
    seen_xref: set[int] = set()
    seen_urls: set[str] = set()
    n_images = 0

    for pno in range(doc.page_count):
        page = doc[pno]
        pnum = pno + 1
        blocks = [b for b in page.get_text("blocks", sort=True) if b[6] == 0]

        # ---- tables ----
        table_rects: list[pymupdf.Rect] = []
        try:
            tabs = page.find_tables().tables
        except Exception:  # noqa: BLE001
            tabs = []
        for t in tabs:
            rows = t.extract()
            if len(rows) < 2 or max((len(r) for r in rows), default=0) < 2:
                continue
            rect = pymupdf.Rect(t.bbox)
            table_rects.append(rect)
            md = table_to_markdown(rows)
            caption, context = _caption_and_context(blocks, rect, TABLE_CAPTION_RE)
            iid = new_id()
            img_name = f"table-p{pnum}-{iid}.png"
            page.get_pixmap(clip=rect + (-4, -4, 4, 4), dpi=FIG_DPI).save(asset_dir / img_name)
            parsed.items.append(
                Item(
                    id=iid, doc_id=doc_id, kind="table", page=pnum,
                    text=f"{caption}\n{md}"[:6000].strip(),
                    content=table_to_html(rows), asset=f"{doc_id}/{img_name}", bbox=_bbox(rect),
                    meta=json.dumps({"caption": caption, "context": context, "rows": len(rows)}),
                )
            )

        # ---- body text (excluding table cells) ----
        body = "\n\n".join(
            b[4] for b in blocks if not any(_overlap(pymupdf.Rect(b[:4]), tr) > 0.6 for tr in table_rects)
        )
        for chunk in chunk_text(body, s.chunk_chars, s.chunk_overlap):
            if len(chunk) < 30:
                continue
            parsed.items.append(Item(id=new_id(), doc_id=doc_id, kind="text", page=pnum, text=chunk))

        # ---- raster images ----
        for info in page.get_images(full=True):
            xref = info[0]
            if xref in seen_xref or n_images >= s.max_images_per_doc:
                continue
            try:
                rects = page.get_image_rects(xref)
            except Exception:  # noqa: BLE001
                rects = []
            if not rects:
                continue
            rect = rects[0] & page.rect
            if rect.is_empty or min(rect.width, rect.height) * FIG_DPI / 72 < s.min_image_px:
                continue
            seen_xref.add(xref)
            n_images += 1
            caption, context = _caption_and_context(blocks, rect, FIG_CAPTION_RE)
            iid = new_id()
            name = f"img-p{pnum}-{iid}.png"
            page.get_pixmap(clip=rect, dpi=FIG_DPI).save(asset_dir / name)
            parsed.items.append(
                Item(
                    id=iid, doc_id=doc_id, kind="image", page=pnum,
                    text=f"{caption}\n{context}".strip() or f"Image on page {pnum}",
                    asset=f"{doc_id}/{name}", bbox=_bbox(rect),
                    meta=json.dumps({"caption": caption, "context": context, "figure": "raster"}),
                )
            )
            parsed.images[iid] = asset_dir / name

        # ---- vector charts / diagrams ----
        for rect in _figure_regions(page, table_rects):
            if n_images >= s.max_images_per_doc:
                break
            n_images += 1
            caption, context = _caption_and_context(blocks, rect, FIG_CAPTION_RE)
            labels = clean(page.get_textbox(rect))[:600]  # axis labels, legends, values
            iid = new_id()
            name = f"chart-p{pnum}-{iid}.png"
            page.get_pixmap(clip=rect & page.rect, dpi=FIG_DPI).save(asset_dir / name)
            parsed.items.append(
                Item(
                    id=iid, doc_id=doc_id, kind="image", page=pnum,
                    text=f"{caption}\n{labels}\n{context}".strip() or f"Chart on page {pnum}",
                    asset=f"{doc_id}/{name}", bbox=_bbox(rect),
                    meta=json.dumps({"caption": caption, "context": context, "figure": "vector", "labels": labels}),
                )
            )
            parsed.images[iid] = asset_dir / name

        # ---- links ----
        for ln in page.get_links():
            uri = ln.get("uri") or ""
            if not uri.startswith(("http://", "https://")) or uri in seen_urls:
                continue
            seen_urls.add(uri)
            anchor = clean(page.get_textbox(ln["from"]))[:200]
            parsed.items.append(_link_item(doc_id, pnum, uri, anchor, _block_around(blocks, ln["from"])))
        for b in blocks:
            for uri in URL_RE.findall(b[4]):
                if uri not in seen_urls:
                    seen_urls.add(uri)
                    parsed.items.append(_link_item(doc_id, pnum, uri, "", clean(b[4])[:300]))

    doc.close()
    return parsed


def _block_around(blocks, rect) -> str:
    for b in blocks:
        if _overlap(pymupdf.Rect(b[:4]), pymupdf.Rect(rect)) > 0.3:
            return clean(b[4])[:300]
    return ""


def _link_item(doc_id: str, page: int, url: str, anchor: str, context: str) -> Item:
    return Item(
        id=new_id(), doc_id=doc_id, kind="link", page=page,
        text=f"{anchor}\n{url}\n{context}".strip(), content=url,
        meta=json.dumps({"anchor": anchor or url, "context": context}),
    )


def render_page(path: Path, page: int, out: Path, dpi: int) -> Path:
    with pymupdf.open(path) as doc:
        if not 1 <= page <= doc.page_count:
            raise ValueError("page out of range")
        out.parent.mkdir(parents=True, exist_ok=True)
        pix = doc[page - 1].get_pixmap(dpi=dpi)
        if out.suffix == ".jpg":
            pix.save(out, jpg_quality=80)
        else:
            pix.save(out)
    return out
