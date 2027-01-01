from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from models import Film, Show
from utils import screening_language

from .base import BaseScraper, fetch_public_html, published_runtime

logger = logging.getLogger(__name__)
BASE = "https://barcelona.cines-verdi.com"
CARTELERA_URLS = (f"{BASE}/cartellera", f"{BASE}/cartelera")

_MONTHS = (
    "gener gen enero ene january jan", "febrer feb febrero february",
    "març mar marzo march", "abril abr april apr", "maig mai mayo may",
    "juny jun junio june", "juliol jul julio july", "agost ago agosto august aug",
    "setembre set septiembre sep september", "octubre oct october",
    "novembre nov noviembre november", "desembre des diciembre dic december dec",
)
_MONTH_MAP = {name: n for n, names in enumerate(_MONTHS, 1) for name in names.split()}
_DATE_RE = re.compile(r"\b(\d{1,2})\s+DE\s+([\wç]+)\.?\s*(\d{4})\b", re.I)
_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
_NAV = {
    "cartellera", "cartelera", "properament", "proximamente", "noticies",
    "contacte", "preus", "privacitat", "temes-legals", "newsletter",
}


def _own_url(href: str) -> str | None:
    url = urlsplit(urljoin(BASE, href or ""))
    if url.scheme != "https" or url.netloc != urlsplit(BASE).netloc:
        return None
    path = url.path.rstrip("/")
    if not path or path.count("/") != 1 or path[1:].lower() in _NAV:
        return None
    return f"{BASE}{path}"


def _blocked(soup) -> bool:
    return any("/.well-known/sgcaptcha/" in (tag.get("content") or "")
               for tag in soup.select("meta[http-equiv]"))


class VerdiScraper(BaseScraper):
    cinema_name = "Verdi"

    def fetch(self) -> list[Film]:
        stubs: list[tuple[str, str]] = []
        for url in CARTELERA_URLS:
            try:
                soup = BeautifulSoup(fetch_public_html(url, timeout=12), "html.parser")
            except Exception as exc:
                logger.warning("Verdi: error llegint %s (%s)", url, type(exc).__name__)
                continue
            if _blocked(soup):
                raise RuntimeError("Verdi: el web demana verificació d'accés")
            stubs = _parse_cartelera(soup)
            if stubs:
                break
        if not stubs:
            raise RuntimeError("Verdi: cartellera sense fitxes de pel·lícules verificables")

        def fetch_detail(stub: tuple[str, str]) -> Film | None:
            title, detail_url = stub
            try:
                detail = BeautifulSoup(fetch_public_html(detail_url, timeout=10), "html.parser")
            except Exception as exc:
                logger.warning("Verdi: error llegint %s (%s)", detail_url, type(exc).__name__)
                return None
            if _blocked(detail):
                logger.warning("Verdi: verificació d'accés a %s", detail_url)
                return None
            shows, _ = _parse_detail_shows(detail)
            if not shows:
                return None
            film = Film(self.cinema_name, title, detail_url, "cartellera", shows,
                        runtime_minutes=published_runtime(detail))
            for label in detail.select("dl dt"):
                if label.get_text(strip=True).casefold() in {"títol original", "título original"}:
                    if value := label.find_next_sibling("dd"):
                        original = value.get_text(" ", strip=True)
                        if original:
                            film.labels.append(original)
                        film._source_titles = (original, f"{title} ({original})")
                    break
            return film

        with ThreadPoolExecutor(max_workers=4) as pool:
            films = [film for film in pool.map(fetch_detail, stubs) if film]
        if not films:
            raise RuntimeError("Verdi: fitxes sense horaris verificables")
        logger.info("Verdi: %d fitxes amb sessions de %d trobades", len(films), len(stubs))
        return films


def _parse_cartelera(soup) -> list[tuple[str, str]]:
    """Read legacy cards and public film cards identified by a title and detail link."""
    out: dict[str, str] = {}
    root = soup.select_one("main") or soup
    for heading in root.select("h2, h3"):
        title = heading.get_text(" ", strip=True)
        if len(title) < 2:
            continue
        containers = [heading, heading.parent]
        if heading.parent and heading.parent.parent:
            containers.append(heading.parent.parent)
        for card in containers:
            if card is None or card.name in {"html", "body", "main", "section"}:
                continue
            if card is not heading and len(card.select("h2, h3")) != 1:
                continue
            anchors = card.select("a[href]")
            if card.name == "a":
                anchors = [card, *anchors]
            for a in anchors:
                url = _own_url(a.get("href", ""))
                if url:
                    out.setdefault(url, title)
                    break
            else:
                continue
            break
    return [(title, url) for url, title in out.items()]


def _parse_catalan_date(raw_date: str, raw_year: str) -> str | None:
    m = _DATE_RE.search(f"{raw_date} {raw_year}".strip())
    if not m or (month := _MONTH_MAP.get(m[2].lower())) is None:
        return None
    try:
        return datetime(int(m[3]), month, int(m[1])).strftime("%Y%m%d")
    except ValueError:
        return None


def _language(anchor) -> str | None:
    raw = anchor.get_text(" ", strip=True).upper()
    if "SUB. CATAL" in raw:
        return "VOSC"
    if "SUB. CASTELL" in raw:
        return "VOSE"
    return screening_language(raw)


def _parse_detail_shows(soup) -> tuple[list[Show], str]:
    """The actual booking link is the session. Parse its date from marked time/date."""
    section = soup.select_one("section.performances-vert") or soup.select_one("main") or soup
    shows: dict[tuple[str, str | None], Show] = {}
    current_date = None
    for node in section.find_all(["time", "h3", "h4", "h5", "strong", "a"]):
        if node.name != "a":
            date_text = node.get_text(" ", strip=True)
            small = node.find_next_sibling("small")
            m = _DATE_RE.search(date_text)
            if m:
                current_date = _parse_catalan_date(date_text, "")
            elif small and re.search(r"\b\d{4}\b", small.get_text()):
                current_date = _parse_catalan_date(date_text, small.get_text(strip=True)) or current_date
            continue
        host = urlsplit(node.get("href", "")).hostname or ""
        start = re.search(r"isPast\(['\"](\d{14})['\"]", node.get("x-show", ""))
        if host != "verdibcn.admit-one.eu" and not start:
            continue
        try:
            if start:
                date_time = datetime.strptime(start[1], "%Y%m%d%H%M%S")
            else:
                clock = _TIME_RE.search(node.get_text(" ", strip=True))
                if not current_date or not clock:
                    continue
                date_time = datetime.strptime(f"{current_date} {clock[1]}:{clock[2]}", "%Y%m%d %H:%M")
        except ValueError:
            continue
        date_time_str = date_time.strftime("%Y%m%d %H:%M")
        lang = _language(node)
        ticket = node["href"] if host == "verdibcn.admit-one.eu" and node["href"].startswith("https://verdibcn.admit-one.eu/") else None
        show = shows.setdefault((date_time_str, lang), Show(date_time_str, language=lang))
        show.ticket_url = show.ticket_url or ticket
    return sorted(shows.values(), key=lambda show: show.datetime), ""
