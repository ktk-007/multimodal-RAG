"""Web page ingestion: main text via trafilatura, plus images (with captions/alt
text), HTML tables and outbound links from the main content area."""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura
from bs4 import BeautifulSoup, Tag
from PIL import Image

from ..config import get_settings
from ..store import Item
from .common import Parsed, chunk_text, clean, new_id, table_to_html, table_to_markdown

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (compatible; MultimodalRAG/1.0; +https://github.com/ktk-007/multimodal-RAG)"
NOISE = ["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "iframe"]
# Navigation / sidebar / message boxes that are <table>s but not data tables (Wikipedia, CMS themes)
LAYOUT_TABLE_CLASSES = {"navbox", "navbox-inner", "navbox-subgroup", "vertical-navbox", "sidebar", "metadata",
                        "ambox", "mbox-small", "tmbox", "ombox", "sistersitebox", "nowraplinks", "toc"}


class UnsafeURL(ValueError):
    pass


def check_url(url: str) -> str:
    """Only allow public http(s) URLs (blocks SSRF into localhost / private networks)."""
    p = urlparse(url.strip())
    if p.scheme not in ("http", "https") or not p.hostname:
        raise UnsafeURL("Only http(s) URLs are supported")
    if get_settings().allow_private_urls:
        return url.strip()
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except socket.gaierror as e:
        raise UnsafeURL(f"Cannot resolve host {p.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise UnsafeURL("URLs pointing to private or local addresses are not allowed")
    return url.strip()


def _client() -> httpx.Client:
    s = get_settings()
    return httpx.Client(headers={"User-Agent": UA}, timeout=s.web_timeout_s, follow_redirects=True)


def fetch(url: str) -> tuple[str, str]:
    check_url(url)
    with _client() as c:
        r = c.get(url)
        r.raise_for_status()
        check_url(str(r.url))  # redirects must stay public too
        return r.text, str(r.url)


def _main_area(soup: BeautifulSoup) -> Tag:
    for sel in ("article", "main", "[role=main]", "#content", ".content", "body"):
        el = soup.select_one(sel)
        if el and len(el.get_text(strip=True)) > 200:
            return el
    return soup.body or soup


def _context(el: Tag, limit: int = 400) -> str:
    for parent in el.parents:
        if parent.name in ("p", "figure", "li", "section", "div", "td"):
            t = clean(parent.get_text(" ", strip=True))
            if len(t) > 20:
                return t[:limit]
    return ""


def _mostly_links(tbl: Tag) -> bool:
    cells = [c for c in tbl.find_all(["td", "th"]) if c.get_text(strip=True)]
    if not cells:
        return True
    link_only = sum(
        1 for c in cells
        if c.find("a") and c.get_text(strip=True) == "".join(a.get_text(strip=True) for a in c.find_all("a"))
    )
    return link_only / len(cells) > 0.7


def _img_src(img: Tag, base: str) -> str:
    src = img.get("src") or img.get("data-src") or img.get("data-original") or ""
    srcset = img.get("srcset") or img.get("data-srcset")
    if srcset:  # pick the largest candidate
        cands = [c.strip().split(" ") for c in srcset.split(",") if c.strip()]
        if cands:
            src = cands[-1][0]
    if not src or src.startswith("data:"):
        return ""
    return urljoin(base, src)


def parse_html(html: str, url: str, doc_id: str) -> Parsed:
    s = get_settings()
    asset_dir = s.assets_dir / doc_id
    asset_dir.mkdir(parents=True, exist_ok=True)
    meta = trafilatura.extract_metadata(html, default_url=url)
    title = (meta.title if meta and meta.title else "") or urlparse(url).netloc
    parsed = Parsed(title=title, source_type="web", pages=0)

    # ---- main text ----
    text = trafilatura.extract(html, url=url, include_tables=False, include_links=False, favor_recall=True) or ""
    for chunk in chunk_text(text, s.chunk_chars, s.chunk_overlap):
        if len(chunk) >= 30:
            parsed.items.append(Item(id=new_id(), doc_id=doc_id, kind="text", text=chunk))

    soup = BeautifulSoup(html, "lxml")
    for t in soup(NOISE):
        t.decompose()
    main = _main_area(soup)

    # ---- tables ----
    for tbl in main.find_all("table"):
        classes = set(tbl.get("class") or []) | set(tbl.get("role", "").split())
        if classes & LAYOUT_TABLE_CLASSES or "presentation" in classes or tbl.find_parent("table"):
            continue
        rows = []
        for tr in tbl.find_all("tr"):
            cells = [clean(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if any(cells):
                rows.append(cells)
        if len(rows) < 2 or max(len(r) for r in rows) < 2:
            continue  # layout table
        if _mostly_links(tbl):
            continue  # link grid (navigation), not data
        cap_el = tbl.find("caption")
        caption = clean(cap_el.get_text(" ", strip=True)) if cap_el else ""
        if not caption:
            h = tbl.find_previous(["h1", "h2", "h3", "h4"])
            caption = clean(h.get_text(" ", strip=True)) if h else ""
        md = table_to_markdown(rows[:200])
        parsed.items.append(
            Item(
                id=new_id(), doc_id=doc_id, kind="table", text=f"{caption}\n{md}"[:6000].strip(),
                content=table_to_html(rows[:200]),
                meta=json.dumps({"caption": caption, "context": "", "rows": len(rows)}),
            )
        )

    # ---- images ----
    seen: set[str] = set()
    n = 0
    with _client() as c:
        for img in main.find_all("img"):
            if n >= s.max_images_per_doc:
                break
            src = _img_src(img, url)
            if not src or src in seen or src.lower().endswith((".svg", ".ico")):
                continue
            seen.add(src)
            try:
                check_url(src)
                r = c.get(src)
                r.raise_for_status()
                im = Image.open(BytesIO(r.content))
                im.load()
            except Exception:  # noqa: BLE001 - skip broken/blocked images
                continue
            if min(im.size) < s.min_image_px:
                continue
            fig = img.find_parent("figure")
            figcap = fig.find("figcaption") if fig else None
            caption = clean(figcap.get_text(" ", strip=True)) if figcap else ""
            alt = clean(img.get("alt") or img.get("title") or "")
            context = _context(img)
            iid = new_id()
            name = f"img-{iid}.png"
            out = asset_dir / name
            _save_image(im, out)
            n += 1
            parsed.items.append(
                Item(
                    id=iid, doc_id=doc_id, kind="image",
                    text="\n".join(x for x in (caption, alt, context) if x) or "Image",
                    asset=f"{doc_id}/{name}",
                    meta=json.dumps({"caption": caption or alt, "context": context, "src": src}),
                )
            )
            parsed.images[iid] = out

    # ---- links ----
    seen_links: set[str] = set()
    host = urlparse(url).netloc
    for a in main.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        anchor = clean(a.get_text(" ", strip=True))
        if not href.startswith(("http://", "https://")) or href in seen_links or href.rstrip("/") == url.rstrip("/"):
            continue
        if len(anchor) < 3:
            continue
        seen_links.add(href)
        context = _context(a, 300)
        parsed.items.append(
            Item(
                id=new_id(), doc_id=doc_id, kind="link", text=f"{anchor}\n{href}\n{context}".strip(), content=href,
                meta=json.dumps({"anchor": anchor, "context": context, "external": urlparse(href).netloc != host}),
            )
        )
        if len(seen_links) >= 300:
            break
    return parsed


def _save_image(im: Image.Image, out: Path) -> None:
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA")
    max_side = 1600
    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side))
    im.save(out, "PNG", optimize=True)
