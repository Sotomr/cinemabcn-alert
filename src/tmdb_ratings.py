from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from collections.abc import Iterable
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import requests

from models import Film
from ratings import is_composite_programme
from utils import DEFAULT_HEADERS

logger = logging.getLogger(__name__)


def sort_films_for_tmdb_priority(films: list[Film], tz_name: str) -> list[Film]:
    """
    Prioriza títulos con sesión en hoy/mañana para que no se queden sin nota
    por el límite TMDB_MAX_FILMS (antes: Verdi+Phenomena agotaban el cupo).
    """
    from zoneinfo import ZoneInfo

    from digest import parse_show_date, two_calendar_days

    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("Europe/Madrid")
    d0, d1 = two_calendar_days(tz)
    win = {d0, d1}

    def in_window(f: Film) -> bool:
        for sh in f.shows:
            sd = parse_show_date(sh)
            if sd is not None and sd in win:
                return True
        return False

    return sorted(
        films,
        key=lambda f: (
            0 if in_window(f) else 1,
            f.cinema.lower(),
            f.title.lower(),
        ),
    )

_CACHE_FILENAME = "tmdb_cache_v10.json"
_MIN_VOTES = 10
_PROJECTION = re.compile(r"\(\s*(?:proyecci[oó]n|projecci[oó])\b[^)]*\)", re.IGNORECASE)
_SOURCE_YEAR = re.compile(r"[\[(](?:[^)\]]+,\s*)?((?:18|19|20)[0-9]{2})\s*[)\]]")


def _int_env(name: str, default: int) -> int:
    v = os.getenv(name)
    if v is None or str(v).strip() == "":
        return default
    try:
        return int(v)
    except ValueError:
        return default


def _clean_title_for_search(title: str) -> str:
    """Quita sufijos VO/versión y ruido para buscar en TMDb (es/ca/en)."""
    t = re.sub(r"\s+", " ", title).strip()
    for pat in (
        r"\(VOSE\)",
        r"\(VOSC\)",
        r"\(VOCAT\)",
        r"\(VO\)",
        r"\(ATMOS\)",
        r"\(4K\)",
        r"\(3D\)",
        r"\(HFR\)",
        r"\(Doblada ESP\)",
        r"\(Doblada Cat\)",
        r"\(En directo\)",
    ):
        t = re.sub(pat, "", t, flags=re.IGNORECASE)
    t = re.sub(
        r"\s*\([^)]*(?:proyección|proyecció|VOSE|VOSC|VOCAT|4K|Dolby|Atmos)[^)]*\)\s*",
        " ",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\s*(?:\([^)]*\)|\[[^\]]*\])", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if " - " in t and len(t) > 42:
        t = t.split(" - ")[0].strip()
    # Verdi y otros: "Pillion VOSE", "El agente secreto VOSE" (sin paréntesis)
    t = re.sub(
        r"\s+(VOSE|VOSC|VOCAT|VOI|V\.O\.|V\.O\.S\.E\.|V\.O\.S\.C\.)\s*$",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    t = re.sub(r"\s+\bVO\b\s*$", "", t, flags=re.IGNORECASE).strip()
    # "Little Amélie Doblada ESP" (sin paréntesis)
    t = re.sub(
        r"\s+Doblada\s+(ESP|CAT|Cast|Català|Catalan)\s*$",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    return t[:120]


def _normalize_for_match(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9\s]", " ", s.lower())
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _search_titles(title: str) -> tuple[tuple[str, ...], int | None]:
    # Phenomena lists the original title after the projection note.
    main, *aliases = _PROJECTION.split(title, maxsplit=1)
    year = _SOURCE_YEAR.search(main)
    titles: dict[str, str] = {}
    for raw in (main, *aliases):
        clean = _clean_title_for_search(raw)
        if len(clean) >= 2:
            titles.setdefault(_normalize_for_match(clean), clean)
    return tuple(titles.values()), int(year[1]) if year else None


def score_tmdb_title_match(query_clean: str, result: dict) -> float:
    """
    Similitud 0–1 entre la consulta limpia y title/original_title del resultado TMDb.
    Mejor que elegir solo por popularidad (fallaba con títulos locales o traducciones).
    """
    qn = _normalize_for_match(query_clean)
    if not qn:
        return 0.0
    best = 0.0
    for key in ("title", "original_title"):
        raw = result.get(key)
        if not raw or not str(raw).strip():
            continue
        tn = _normalize_for_match(str(raw))
        if not tn:
            continue
        seq = SequenceMatcher(None, qn, tn).ratio()
        qset = set(qn.split())
        tset = set(tn.split())
        jac = 0.0
        if qset and tset:
            jac = len(qset & tset) / len(qset | tset)
        blended = max(seq, jac)
        if qn == tn:
            blended = 1.0
        elif qn in tn or tn in qn:
            blended = max(blended, 0.82)
        best = max(best, blended)
    return best


def pick_best_tmdb_search_result(
    title: str, results: Iterable[dict]
) -> Optional[dict]:
    """
    Elige el mejor candidato de la lista de resultados de /search/movie.
    Si la similitud es baja o el nombre es ambiguo, no asigna una película.
    """
    if is_composite_programme(title):
        return None
    titles, year = _search_titles(title)
    if not titles:
        return None
    scored: dict[int, tuple[float, int, dict]] = {}
    for r in results:
        movie_id = r.get("id")
        if not movie_id:
            continue
        distance = 0
        if year is not None:
            release = re.match(r"[0-9]{4}(?=-|$)", r.get("release_date") or "")
            if not release or (distance := abs(year - int(release[0]))) > 1:
                continue
        score = max(score_tmdb_title_match(query, r) for query in titles)
        previous = scored.get(movie_id)
        if previous is None or (-score, distance) < (-previous[0], previous[1]):
            scored[movie_id] = (score, distance, r)
    if not scored:
        return None
    ranked = sorted(scored.values(), key=lambda candidate: (-candidate[0], candidate[1]))
    best_s, best_distance, best_r = ranked[0]
    if best_s < 0.80:
        return None
    if any(best_s - score < 0.06 and distance <= best_distance for score, distance, _ in ranked[1:]):
        return None
    return best_r


def _search_query_variants(clean: str) -> list[str]:
    """Variantes para cuando el título en cartelera no coincide con el de TMDb."""
    out: list[str] = []
    if clean and len(clean) >= 2:
        out.append(clean.strip())
    for sep in (" — ", " – ", " - "):
        if sep in clean:
            head = clean.split(sep)[0].strip()
            if len(head) >= 3:
                out.append(head)
    stripped = re.sub(
        r"^(el|la|los|las|les|els|un|una|uns|unes|l\'|ll\')\s+",
        "",
        clean.strip(),
        flags=re.IGNORECASE,
    ).strip()
    if stripped != clean.strip() and len(stripped) >= 3:
        out.append(stripped)
    # Catalan: "L'arquitecte" vs ficha "El arquitecto" / "The Architect"
    if re.match(r"^l['\u2019]", clean.strip(), re.I):
        tail = re.sub(r"^l['\u2019]\s*", "", clean.strip(), count=1, flags=re.I).strip()
        if len(tail) >= 3:
            out.append(tail)
    seen: set[str] = set()
    uniq: list[str] = []
    for x in out:
        k = x.casefold()
        if k not in seen:
            seen.add(k)
            uniq.append(x)
    return uniq[:5]


TMDB_SEARCH = "https://api.themoviedb.org/3/search/movie"
TMDB_MOVIE = "https://api.themoviedb.org/3/movie"


def _cache_path(data_dir: Path) -> Path:
    return data_dir / _CACHE_FILENAME


def _load_cache(path: Path) -> dict[str, dict | None]:
    if not path.is_file():
        return {}
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        return cached if isinstance(cached, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _save_cache(path: Path, cache: dict[str, dict | None]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def _search_movie(
    api_key: str, title: str, *, delay_s: float = 0.12
) -> Optional[dict]:
    queries, _ = _search_titles(title)
    if not queries or is_composite_programme(title):
        return None
    results: list[dict] = []
    steps = [(q, lang) for q in queries for lang in ("es-ES", "en-US", "ca-ES")]
    variants = _search_query_variants(queries[0])
    if len(variants) > 1 and variants[1].casefold() not in {q.casefold() for q in queries}:
        steps.extend((variants[1], lang) for lang in ("es-ES", "en-US"))
    for i, (q, lang) in enumerate(steps):
        r = requests.get(
            TMDB_SEARCH,
            params={
                "api_key": api_key,
                "query": q[:120],
                "language": lang,
                "region": "ES",
                "include_adult": "false",
            },
            headers=DEFAULT_HEADERS,
            timeout=20,
        )
        r.raise_for_status()
        results.extend((r.json().get("results") or [])[:20])
        if i < len(steps) - 1:
            time.sleep(delay_s)
    return pick_best_tmdb_search_result(title, results)


def _movie_detail(api_key: str, movie_id: int) -> dict:
    r = requests.get(
        f"{TMDB_MOVIE}/{movie_id}",
        params={
            "api_key": api_key,
            "append_to_response": "external_ids",
            "language": "es-ES",
        },
        headers=DEFAULT_HEADERS,
        timeout=20,
    )
    r.raise_for_status()
    return r.json()


def _format_rating_line(
    vote: float,
    imdb_id: Optional[str],
    tmdb_id: Optional[int] = None,
) -> str:
    parts = [f"★ {vote:.1f} TMDb"]
    if imdb_id:
        parts.append(f'<a href="https://www.imdb.com/title/{imdb_id}/">fitxa IMDb</a>')
    elif tmdb_id:
        parts.append(
            f'<a href="https://www.themoviedb.org/movie/{tmdb_id}">fitxa TMDb</a>'
        )
    return " ".join(parts)


def _rating_is_reliable(vote: float, vote_count: int, min_votes: int) -> bool:
    """
    Evita ★ 0.0. TMDB_MIN_VOTES filtra estrenos con pocos votos en TMDb (no en IMDb):
    una película famosa puede tener ya nota en IMDb pero aún <N votos en TMDb.
    """
    if vote <= 0.01:
        return False
    if vote_count < min_votes:
        return False
    return True


def enrich_films_with_ratings(
    films: list[Film],
    api_key: str | None,
    *,
    data_dir: Path,
    max_films: int = 50,
    delay_s: float = 0.12,
    min_votes: int | None = None,
) -> None:
    """
    Nota media desde TMDb + enlace IMDb si existe (mismo endpoint con external_ids).
    Requiere TMDB_API_KEY (gratis en themoviedb.org).
    """
    if not api_key:
        logger.info("TMDB_API_KEY no definida: sin notas.")
        return

    configured_votes = min_votes if min_votes is not None else _int_env("TMDB_MIN_VOTES", _MIN_VOTES)
    required_votes = max(_MIN_VOTES, configured_votes)

    cache = _load_cache(_cache_path(data_dir))
    enriched = 0
    skipped = False
    for film in films:
        if is_composite_programme(film.title):
            continue
        queries, year = _search_titles(film.title)
        if not queries:
            continue
        key = json.dumps([year, *(q.casefold() for q in queries)], ensure_ascii=False)
        if key not in cache:
            if enriched >= max_films:
                skipped = True
                continue
            try:
                match = _search_movie(api_key, film.title, delay_s=delay_s)
                time.sleep(delay_s)
                if match is None:
                    cache[key] = None
                    continue
                movie_id = int(match["id"])
                detail = _movie_detail(api_key, movie_id)
                time.sleep(delay_s)
                enriched += 1
                imdb_id = (detail.get("external_ids") or {}).get("imdb_id")
                cache[key] = {
                    "tmdb_id": movie_id,
                    "imdb_id": imdb_id if imdb_id and re.fullmatch(r"tt[0-9]{7,12}", imdb_id) else None,
                    "vote_average": float(detail.get("vote_average") or 0),
                    "vote_count": int(detail.get("vote_count") or 0),
                }
            except Exception as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                logger.warning("TMDb: %s — %s (HTTP %s)", film.title[:60], type(e).__name__, status)
                if status in {401, 403, 429}:
                    break
                continue

        if (cached := cache[key]) is None:
            continue
        if cached["imdb_id"]:
            film.imdb_id = cached["imdb_id"]
        vote = cached["vote_average"]
        if _rating_is_reliable(vote, cached["vote_count"], required_votes):
            film.rating = _format_rating_line(vote, cached["imdb_id"], cached["tmdb_id"])

    if skipped:
        logger.warning("TMDb: límite de películas (%s)", max_films)

    _save_cache(_cache_path(data_dir), cache)
