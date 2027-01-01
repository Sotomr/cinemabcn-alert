from __future__ import annotations

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import List
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from models import Film, Show
from utils import screening_language, split_screening_version

from .base import BaseScraper, minutes_from_text

logger = logging.getLogger(__name__)


def _ensure_scheme(url: str) -> str:
    url = url.strip()
    if not url.startswith("http"):
        return "https://" + url
    return url


# Sitio actual (2025–2026): programación en phenomena-experience.com
DEFAULT_URLS = (
    "https://phenomena-experience.com/index?pag=cartelera",
    "https://www.phenomena.cat/cartelera/",
    "https://www.phenomena.cat/",
)

_DATE_DMY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_TIME_H = re.compile(r"^(\d{1,2}):(\d{2})\s*h?\s*$", re.I)
_PROJECTION = re.compile(r"\s*\(Proyecci[oó]n(?: en)?\s+([^()]*)\)\s*$", re.I)
_VERSION_AND_FORMAT = re.compile(
    r"\s+((?:VOSE|VOE|VOSC|VO)\s+y\s+(?:4K|3D|[37]0\s*mm|Dolby Atmos))$",
    re.I,
)


def _parse_title(element) -> tuple[str, str, str | None, str | None]:
    parts = element.select(":scope > .ver-ficha")
    title = (parts[0] if parts else element).get_text(" ", strip=True)
    original = parts[1].get_text(" ", strip=True) if len(parts) > 1 else ""
    annotation = _PROJECTION.search(title) or _VERSION_AND_FORMAT.search(title)
    if annotation:
        title = title[:annotation.start()].rstrip()
        description = annotation[1]
        language = screening_language(description)
        formats = [
            part for part in re.split(r"\s*,\s*|\s+y\s+", description, flags=re.I)
            if not screening_language(part)
        ]
        projection_format = ", ".join(formats) or None
    else:
        title, language = split_screening_version(title)
        projection_format = None

    parenthetical = re.search(r"\s*\(([^()]*)\)$", title)
    if original and parenthetical and parenthetical[1].casefold() == original.casefold():
        title = title[:parenthetical.start()].rstrip()
    return title, original, language, projection_format


def _parse_shows_from_block(block) -> List[Show]:
    """Sesiones en .lista-sesiones: .fch-format (DD/MM/YYYY) + .sesiones-dia horas."""
    shows: List[Show] = []
    lista = block.select_one(".lista-sesiones")
    if not lista:
        return shows

    current: date | None = None
    for node in lista.children:
        if getattr(node, "name", None) is None:
            continue
        cls = node.get("class") or []
        if "fch-format" in cls:
            current = None
            txt = node.get_text(strip=True)
            m = _DATE_DMY.match(txt)
            if m:
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                try:
                    current = date(y, mo, d)
                except ValueError:
                    current = None
            continue
        if "sesiones-dia" not in cls or current is None:
            continue
        for ses in node.select(".grupo.cont-ses div"):
            raw = ses.get_text(strip=True)
            tm = _TIME_H.fullmatch(raw)
            if not tm:
                continue
            hh = tm.group(1).zfill(2)
            mm = tm.group(2)
            if int(hh) > 23 or int(mm) > 59:
                continue
            shows.append(Show(datetime=f"{current.strftime('%Y%m%d')} {hh}:{mm}"))
    return shows


def _parse_experience_cartelera(soup, base_url: str) -> List[Film]:
    out: List[Film] = []
    seen: set[str] = set()

    for block in soup.select("div.cartelera.bloque50"):
        tit_el = block.select_one(".cartelera-titulo")
        if not tit_el:
            continue
        title, original, language, projection_format = _parse_title(tit_el)
        if not title or len(title) < 2:
            continue

        a = block.select_one(".cartelera-imagen a[href]") or block.select_one(
            "a[href*='pag=ficha']"
        )
        url = ""
        if a and a.get("href"):
            href = a["href"].strip()
            url = href if href.startswith("http") else urljoin(base_url, href)

        shows = _parse_shows_from_block(block)
        for show in shows:
            show.language = language
            show.projection_format = projection_format
        key = url or title.lower()
        if key in seen:
            continue
        seen.add(key)

        out.append(
            Film(
                cinema="Phenomena",
                title=title,
                url=url,
                source_section="cartelera",
                shows=shows,
                labels=[original] if original and original.casefold() != title.casefold() else [],
            )
        )
    return out


def _parse_legacy_links(soup, base_url: str) -> List[Film]:
    """Fallback si cambia el HTML (solo títulos + enlaces)."""
    seen: set[str] = set()
    out: List[Film] = []

    for sel in ("article.film", "article.pelicula", "div.film-item", "li.cartelera-item"):
        for node in soup.select(sel):
            a = node.find("a", href=True)
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            href = a["href"].strip()
            if not title or len(title) < 2:
                continue
            url = href if href.startswith("http") else urljoin(base_url, href)
            if url in seen:
                continue
            seen.add(url)
            out.append(
                Film(
                    cinema="Phenomena",
                    title=title,
                    url=url,
                    source_section="cartelera",
                    labels=[],
                )
            )

    if out:
        return out

    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if not any(x in href for x in ("/pelicula/", "/film/", "/movie/", "/cine/", "pag=ficha")):
            continue
        if href.startswith("#") or "facebook.com" in href or "twitter.com" in href:
            continue
        title = a.get_text(" ", strip=True)
        if not title or len(title) < 3 or len(title) > 180:
            continue
        url = href if href.startswith("http") else urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        out.append(
            Film(
                cinema="Phenomena",
                title=title,
                url=url,
                source_section="cartelera",
                labels=[],
            )
        )

    return out


def _apply_detail(film: Film, detail) -> None:
    for label in detail.select(".ficha-informacion-etiqueta b"):
        value = label.find_next_sibling("span")
        if value is None:
            continue
        field = label.get_text(strip=True).rstrip(":").casefold()
        text = value.get_text(" ", strip=True)
        if field == "duración":
            film.runtime_minutes = minutes_from_text(text)
        elif field == "año" and re.fullmatch(r"(?:18|19|20)[0-9]{2}", text):
            film.release_year = int(text)


class PhenomenaScraper(BaseScraper):
    cinema_name = "Phenomena"

    def fetch(self) -> List[Film]:
        from utils import fetch_soup

        urls: List[str] = []
        env = os.getenv("PHENOMENA_BASE_URL")
        if env:
            urls.append(env.strip().rstrip("/"))
        urls.extend(u for u in DEFAULT_URLS if u not in urls)

        last_error: Exception | None = None
        for base in urls:
            try:
                base = _ensure_scheme(base)
                soup = fetch_soup(base)
                films = _parse_experience_cartelera(soup, base)
                if films:
                    today = datetime.now(ZoneInfo("Europe/Madrid")).date()
                    start, end = today.strftime("%Y%m%d"), (today + timedelta(days=6)).strftime("%Y%m%d")
                    def fill_detail(film: Film) -> None:
                        if urlsplit(film.url).netloc != urlsplit(base).netloc or not any(
                            start <= show.datetime[:8] <= end for show in film.shows
                        ):
                            return
                        try:
                            detail = fetch_soup(film.url, timeout=5, retries=1)
                        except Exception:
                            return
                        _apply_detail(film, detail)
                    with ThreadPoolExecutor(max_workers=4) as pool:
                        list(pool.map(fill_detail, films))
                    with_shows = sum(1 for f in films if f.shows)
                    logger.info(
                        "Phenomena: %s películas (%s con sesiones) — %s",
                        len(films),
                        with_shows,
                        base,
                    )
                    return films
                legacy = _parse_legacy_links(soup, base)
                if legacy:
                    logger.info(
                        "Phenomena: %s películas (sin bloques cartelera; solo enlaces) — %s",
                        len(legacy),
                        base,
                    )
                    return legacy
                logger.warning("Phenomena: 0 títulos en %s; probando siguiente URL", base)
            except Exception as e:
                last_error = e
                logger.warning("Phenomena: fallo %s: %s", base, e)

        if last_error:
            logger.error(
                "Phenomena: no se pudo obtener cartelera. "
                "Configura PHENOMENA_BASE_URL con la URL vigente del cine. "
                "Último error: %s",
                last_error,
            )
        return []
