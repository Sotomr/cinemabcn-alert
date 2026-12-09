from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, Optional

import requests

from imdb_identity import film_identity_hint, title_key
from models import Film
from ratings import imdb_id, set_tmdb_score
from utils import DEFAULT_HEADERS, normalize_title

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

# Nueva versión de caché si cambian criterios de confianza (evita notas viejas ★ 0.0)
_CACHE_FILENAME = "tmdb_cache_v11.json"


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
        r"\(Proyección[^)]*\)",
        r"\(proyección[^)]*\)",
    ):
        t = re.sub(pat, "", t, flags=re.IGNORECASE)
    t = re.sub(
        r"\s*\([^)]*(?:proyección|proyecció|VOSE|VOSC|VOCAT|4K|Dolby|Atmos)[^)]*\)\s*",
        " ",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\s*\([^)]*\)", " ", t)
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
    return t[:120] if t else title[:120]


def _normalize_for_match(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9\s]", " ", s.lower())
    s = re.sub(r"\s+", " ", s).strip()
    return s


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
    query_clean: str, results: list[dict]
) -> Optional[dict]:
    """
    Elige el mejor candidato de la lista de resultados de /search/movie.
    Si la similitud es baja o el nombre es ambiguo, no asigna una película.
    """
    if not results:
        return None
    scored: list[tuple[float, float, dict]] = []
    for r in results:
        if not r.get("id"):
            continue
        s = score_tmdb_title_match(query_clean, r)
        pop = float(r.get("popularity") or 0.0)
        scored.append((s, pop, r))
    if not scored:
        return None
    scored.sort(key=lambda x: (-x[0], -x[1]))
    best_s, _, best_r = scored[0]
    if best_s < 0.80:
        return None
    if len(scored) > 1 and best_s - scored[1][0] < 0.06:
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


def _merge_tmdb_results(pool: dict[int, dict], results: list[dict]) -> None:
    for r in results:
        mid = r.get("id")
        if mid is None:
            continue
        mid = int(mid)
        pop = float(r.get("popularity") or 0.0)
        prev = pool.get(mid)
        if prev is None or pop > float(prev.get("popularity") or 0.0):
            pool[mid] = r


TMDB_SEARCH = "https://api.themoviedb.org/3/search/movie"
TMDB_MOVIE = "https://api.themoviedb.org/3/movie"
TMDB_FIND = "https://api.themoviedb.org/3/find"


def _cache_path(data_dir: Path) -> Path:
    return data_dir / _CACHE_FILENAME


def _load_cache(path: Path) -> Dict[str, dict]:
    if not path.is_file():
        return {}
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
        return cache if isinstance(cache, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _save_cache(path: Path, cache: Dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def _search_movie(
    api_key: str, title: str, *, release_year: int | None = None, delay_s: float = 0.12
) -> Optional[dict]:
    clean = _clean_title_for_search(title)
    key = title_key(clean)
    if len(key) < 4 and not release_year:
        return None
    pool: dict[int, dict] = {}
    for language in ("es-ES", "en-US", "ca-ES"):
        params = dict(api_key=api_key, query=clean, language=language, region="ES", include_adult="false")
        if release_year:
            params["primary_release_year"] = release_year
        response = requests.get(TMDB_SEARCH, params=params, headers=DEFAULT_HEADERS, timeout=20)
        response.raise_for_status()
        data = response.json()
        # If not all results were checked, we cannot assert exact uniqueness.
        if (data.get("total_pages") or 0) > 1:
            return None
        for match in data.get("results") or ():
            if not match.get("id"):
                continue
            if release_year and str(match.get("release_date") or "")[:4] != str(release_year):
                continue
            if key and key in {title_key(match.get(field) or "") for field in ("title", "original_title")}:
                pool[match["id"]] = match
        if len(pool) > 1:
            return None
        if delay_s:
            time.sleep(delay_s)
    return next(iter(pool.values())) if pool else None


def _find_movie(api_key: str, identity: str) -> Optional[dict]:
    response = requests.get(
        f"{TMDB_FIND}/{identity}",
        params={"api_key": api_key, "external_source": "imdb_id"},
        headers=DEFAULT_HEADERS, timeout=20,
    )
    response.raise_for_status()
    results = [match for match in response.json().get("movie_results") or () if match.get("id")]
    return results[0] if len(results) == 1 else None


def _movie_detail(api_key: str, movie_id: int) -> dict:
    r = requests.get(
        f"{TMDB_MOVIE}/{movie_id}",
        params={
            "api_key": api_key,
            "append_to_response": "external_ids,credits",
            "language": "es-ES",
        },
        headers=DEFAULT_HEADERS,
        timeout=20,
    )
    r.raise_for_status()
    return r.json()


def _format_rating_line(
    vote: float,
    _vote_count: int,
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


_ARTWORK_PATH = re.compile(r"/[A-Za-z0-9_-]{1,128}\.jpg", re.ASCII)


def valid_artwork_path(value: object) -> str | None:
    """Accept an exact movie artwork filename; never arbitrary URLs or paths."""
    return value if isinstance(value, str) and _ARTWORK_PATH.fullmatch(value) else None


def _rating_is_reliable(vote: float, vote_count: int, min_votes: int) -> bool:
    """
    Evita ★ 0.0. TMDB_MIN_VOTES filtra estrenos con pocos votos en TMDb (no en IMDb):
    una película famosa puede tener ya nota en IMDb pero aún <N votos en TMDb.
    """
    if not 0 < vote <= 10:
        return False
    if vote_count < max(1, min_votes):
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
    collect_scores: bool = True,
) -> None:
    """
    Fetch official artwork and media identity in the existing detail call.
    Scoring can be disabled for the IMDb-only guide.
    """
    if not api_key:
        logger.info("TMDB_API_KEY no definida: sense dades TMDb.")
        return

    mv = min_votes if min_votes is not None else _int_env("TMDB_MIN_VOTES", 1)

    path = _cache_path(data_dir)
    try:
        # A local repeated run can reuse today's data without persisting stale
        # votes forever. The scheduled job gets a clean workspace each day.
        cache = _load_cache(path) if time.time() - path.stat().st_mtime < 18 * 3600 else {}
    except OSError:
        cache = {}
    attempts = 0
    dirty = False
    for film in sorted(films, key=lambda movie: not bool(imdb_id(movie))):
        expected = imdb_id(film)
        _, release_year = film_identity_hint(film)
        directors = {title_key(n) for n in getattr(film, "_source_directors", ()) if title_key(n)}
        local_year = getattr(film, "_source_release_year", None) if directors else None
        if not expected and getattr(film, "_imdb_identity_ambiguous", False) and not directors:
            continue
        key = f"id:{expected}" if expected else (
            f"title:{title_key(_clean_title_for_search(film.title))}:{release_year or local_year or ''}"
            f":{','.join(sorted(directors))}"
        )
        stored = cache.get(key)
        try:
            if stored is None:
                if attempts >= max_films:
                    continue
                attempts += 1
                match = _find_movie(api_key, expected) if expected else _search_movie(
                    api_key, film.title, release_year=release_year or local_year, delay_s=delay_s,
                )
                if not match and local_year and not release_year and not expected:
                    match = _search_movie(api_key, film.title, delay_s=delay_s)
                if not match:
                    cache[key] = {}
                    dirty = True
                    continue
                movie_id = int(match["id"])
                detail = _movie_detail(api_key, movie_id)
                if delay_s:
                    time.sleep(delay_s)
                if detail.get("id") != movie_id:
                    continue
                external = (detail.get("external_ids") or {}).get("imdb_id")
                if not isinstance(external, str) or not re.fullmatch(r"tt[0-9]{7,12}", external):
                    external = None
                if expected and external != expected:
                    logger.warning("TMDb: identitat no confirmada per al títol %s", film.title[:60])
                    cache[key] = {}
                    dirty = True
                    continue
                if not expected and release_year and str(detail.get("release_date") or "")[:4] != str(release_year):
                    continue
                if not expected and directors:
                    crew = (detail.get("credits") or {}).get("crew") or []
                    found = {title_key(str(member.get("name") or "")) for member in crew
                             if isinstance(member, dict) and member.get("job") == "Director"}
                    if not directors & found:
                        continue
                verified_artwork = bool(expected or release_year or directors)
                stored = {
                    "id":movie_id, "imdb_id":external,
                    "vote":detail.get("vote_average"), "votes":detail.get("vote_count"),
                    "poster_path":valid_artwork_path(detail.get("poster_path")) if verified_artwork else None,
                    "backdrop_path":valid_artwork_path(detail.get("backdrop_path")) if verified_artwork else None,
                }
                cache[key] = stored
                dirty = True
            if not stored:
                continue
            external = stored.get("imdb_id")
            if expected and external != expected:
                continue
            if external:
                film.imdb_id = external
            film.poster_path = valid_artwork_path(stored.get("poster_path"))
            film.backdrop_path = valid_artwork_path(stored.get("backdrop_path"))
            if not collect_scores:
                continue
            va, vc = float(stored.get("vote") or 0), int(stored.get("votes") or 0)
            if _rating_is_reliable(va, vc, mv):
                set_tmdb_score(film, va, external)
                film.rating = _format_rating_line(va, vc, external, stored["id"])
        except (ValueError, TypeError, KeyError, requests.RequestException) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            logger.warning("TMDb: %s — %s (HTTP %s)", film.title[:60], type(exc).__name__, status)
            if status in {401, 403, 429}:
                break
    if attempts >= max_films:
        logger.info("TMDb: pressupost de consultes per execució (%s)", max_films)
    if dirty:
        _save_cache(path, cache)
