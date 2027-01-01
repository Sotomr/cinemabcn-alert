"""A short, forward-looking cinema guide; ratings never gate session visibility."""
from __future__ import annotations

import html
import re
from collections import defaultdict
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from models import Film
from imdb_identity import film_identity_hint, source_original_titles, title_key
from notifier import TELEGRAM_MAX
from ratings import SCORE_WEIGHTS, imdb_id, is_composite_programme, rating_summary
from tmdb_ratings import valid_artwork_path
from utils import film_title_dedupe_key

DAYS = ("dl.", "dt.", "dc.", "dj.", "dv.", "ds.", "dg.")
RATING_LABELS = {
    frozenset({"imdb"}): "Només IMDb",
    frozenset({"tmdb"}): "Només TMDb",
    frozenset({"imdb", "tmdb"}): "IMDb 70% + TMDb 30%",
}


def seven_days(now: datetime) -> tuple[datetime, datetime]:
    """Seven consecutive Barcelona dates: today and the next six."""
    if now.tzinfo is None:
        raise ValueError("A timezone-aware clock is required")
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=7)


def window(now: datetime) -> tuple[datetime, datetime]:
    """Telegram and the web share the seven dates; Telegram excludes past times."""
    _, end = seven_days(now)
    return now, end


def film_links(title: str, imdb_id: str | None) -> dict:
    term = title.strip()[:160]
    confirmed = bool(imdb_id and re.fullmatch(r"tt[0-9]{7,12}", imdb_id))
    return {
        "imdb": {"label": "IMDb", "exact": confirmed, "url":
                 f"https://www.imdb.com/title/{imdb_id}/" if confirmed
                 else "https://www.imdb.com/find/?" + urlencode({"q": term, "s": "tt"})},
        "filmaffinity": {"label": "FilmAffinity", "exact": False, "url":
                         "https://www.filmaffinity.com/es/search.php?" + urlencode({"stext": term, "stype": "title"})},
        "letterboxd": {"label": "Letterboxd", "exact": confirmed, "url":
                       f"https://letterboxd.com/imdb/{imdb_id}" if confirmed
                       else "https://letterboxd.com/search/films/" + quote(term, safe="") + "/"},
    }


def display_title(title: str) -> str:
    main = re.split(r"\s*\(\s*pro(?:y|j)ecci[oó]", title, maxsplit=1, flags=re.IGNORECASE)[0]
    main = re.sub(r"\s*\(?(?:VOSE|VOSC|VOCAT|ATMOS)\)?\s*$", "", main, flags=re.IGNORECASE).strip()
    return main.capitalize() if main.isupper() else main or title


def qualified_url(value: str) -> str:
    try:
        p = urlsplit(value or "")
        if p.scheme in ("https", "http") and p.hostname and not (p.username or p.password):
            return value
    except ValueError:
        pass
    return ""


def session_time(raw: str, now: datetime) -> datetime | None:
    try:
        if re.fullmatch(r"[0-9]{8} [0-9]{2}:[0-9]{2}", raw):
            # Legacy official scrapers report Barcelona wall time.
            local = datetime.strptime(raw, "%Y%m%d %H:%M").replace(tzinfo=ZoneInfo("Europe/Madrid"))
        else:
            local = datetime.fromisoformat(raw)
            if local.tzinfo is None:
                return None
        return local.astimezone(now.tzinfo)
    except (TypeError, ValueError, OverflowError):
        return None


def build_guide(
    films: list[Film],
    unavailable: dict[str, str],
    configured: list[str],
    now: datetime,
    *,
    complete_week: bool = False,
    include_tmdb_scores: bool = False,
) -> dict:
    start, end = seven_days(now) if complete_week else window(now)
    groups: dict[tuple, dict] = {}
    runtime_priorities: dict[tuple, int] = {}
    counts = dict.fromkeys(configured, 0)
    unique_sessions: set[tuple] = set()
    candidates = []
    identities: dict[str, set[str]] = defaultdict(set)
    years: dict[str, set[int]] = defaultdict(set)
    for film in films:
        times = [(s, session_time(s.datetime, now)) for s in film.shows]
        if not any(t is not None and start <= t < end for _, t in times):
            continue
        title = display_title(film.title)
        title_hints, year = film_identity_hint(film)
        normalized = title_hints[0] if title_hints else title_key(film_title_dedupe_key(film.title))
        identifier = imdb_id(film)
        if identifier:
            identities[normalized].add(identifier)
        if year:
            years[normalized].add(year)
        candidates.append((film, times, title, normalized, year, identifier))
    for film, times, title, normalized, year, identifier in candidates:
        summary = rating_summary(film)
        scores = summary.scores if summary else {}
        score = summary.score if summary else None
        if not include_tmdb_scores:
            score = scores.get("imdb")
            scores = {"imdb": score} if score is not None else {}
        source = RATING_LABELS.get(frozenset(scores), "")
        source_count = len(scores)
        weights = dict(SCORE_WEIGHTS) if source_count == 2 else {}
        # A known conflict never absorbs an unidentified showing. Exact title
        # fallback is allowed only when the observed identities and years agree.
        ambiguous = len(identities[normalized]) > 1 or len(years[normalized]) > 1
        composite = is_composite_programme(film.title)
        if not identifier and not composite and not ambiguous and identities[normalized]:
            identifier = next(iter(identities[normalized]))
        key = ("id", identifier) if identifier else (
            "title", normalized, year if ambiguous else None,
            film.cinema if composite or (ambiguous and year is None) or len(normalized) < 4 else "",
        )
        item = groups.setdefault(key, dict(title=title, score=score, source=source,
                                            source_count=source_count, scores=scores, weights=weights,
                                            imdb_id=identifier, year=year, aliases=[],
                                            links=film_links(title, identifier), sessions=[],
                                            poster_path=None, backdrop_path=None, runtime_minutes=None))
        if film.runtime_minutes is not None and film._runtime_priority > runtime_priorities.get(key, -1):
            item["runtime_minutes"] = film.runtime_minutes
            runtime_priorities[key] = film._runtime_priority
        if item["title"] != title and title not in item["aliases"]:
            item["aliases"].append(title)
        if imdb_id(film):
            for name in source_original_titles(film):
                if title_key(name) != title_key(item["title"]) and name not in item["aliases"]:
                    item["aliases"].append(name)
        if not item["year"] and year:
            item["year"] = year
        if film.cinema == "Filmoteca" and len(film_identity_hint(film)[0]) > 1:
            movie_names = re.fullmatch(r"(.+?)\s+\(([^()]*)\)(?:\s*\([0-9]{4}\))?",title)
            if movie_names:
                for name in movie_names.groups():
                    if name != item["title"] and name not in item["aliases"]:
                        item["aliases"].append(name)
        if (source_count, score is not None) > (item["source_count"], item["score"] is not None):
            item.update(score=score, source=source, source_count=source_count, scores=scores, weights=weights)
        for artwork in ("poster_path","backdrop_path"):
            if item[artwork] is None:
                item[artwork] = valid_artwork_path(getattr(film,artwork,None))
        for show, epoch in times:
            if epoch is None or not start <= epoch < end:
                continue
            stamp = epoch.isoformat()
            dedupe = (key, film.cinema, stamp, show.language or "", show.room or "", show.projection_format or "")
            if dedupe in unique_sessions:
                continue
            unique_sessions.add(dedupe)
            counts[film.cinema] = counts.get(film.cinema, 0) + 1
            item["sessions"].append(dict(title=title, cinema=film.cinema, at=stamp, url=qualified_url(film.url),
                                         language=show.language, room=show.room, source=film.source_section,
                                         ticket_url=qualified_url(show.ticket_url) if show.ticket_url else None,
                                         projection_format=show.projection_format))
    items = list(groups.values())
    for item in items:
        item["sessions"].sort(key=lambda s: (s["at"], s["cinema"]))
    items.sort(key=lambda i: (i["score"] is None, -(i["score"] or 0), -i["source_count"],
                              i["sessions"][0]["at"], i["title"].casefold()))
    return dict(as_of=now.isoformat(), start=start.isoformat(), before=end.isoformat(), cinemas=counts,
                unavailable=unavailable, films=items)


def _line_link(label: str, url: str) -> str:
    safe = html.escape(qualified_url(url) if url and len(url) <= 900 else "", quote=True)
    label = html.escape(label)
    return f'<a href="{safe}">{label}</a>' if 0 < len(safe) <= 900 else label


def _short_text(value: str, limit: int) -> str:
    if len(value) > limit:
        value = value[:limit - 1] + "…"
    return " ".join(value.split())


def _web_link(base: str, session: dict, title: str) -> str:
    if not qualified_url(base) or len(base) > 900:
        return ""
    url = urlsplit(base)
    params = [(key, value) for key, value in parse_qsl(url.query, keep_blank_values=True) if key not in {"dia", "q"}]
    params.extend([("dia", session["at"][:10]), ("q", title)])
    return urlunsplit(url._replace(query=urlencode(params)))


def _film_sessions(sessions: list[dict], cap: int) -> list[dict]:
    # Keep one session from each cinema, then fill the remaining slots in order.
    first_by_cinema = {}
    for index, session in enumerate(sessions):
        first_by_cinema.setdefault(session["cinema"], index)
    selected = set(first_by_cinema.values())
    for index in range(len(sessions)):
        if len(selected) >= cap:
            break
        selected.add(index)
    return [sessions[index] for index in sorted(selected)]


def _telegram_chunks(head: str, blocks: list[list[str]]) -> list[str]:
    messages = []
    buf = head
    for block in blocks:
        section = "\n\n" + "\n".join(block)
        if len((buf + section).encode("utf-16-le")) // 2 <= TELEGRAM_MAX:
            buf += section
            continue
        if buf != head:
            messages.append(buf)
        buf = head
        separator = "\n\n"
        for line in block:
            combined = buf + separator + line
            if len(combined.encode("utf-16-le")) // 2 > TELEGRAM_MAX:
                messages.append(buf)
                buf = head + "\n\n" + line
            else:
                buf = combined
            separator = "\n"
    messages.append(buf)
    return messages


def telegram_guide(
    guide: dict, top: int = 6, max_sessions_per_film: int = 12, *, web_guide_url: str | None = None,
) -> list[str]:
    start = datetime.fromisoformat(guide["as_of"])
    end = datetime.fromisoformat(guide["before"]) - timedelta(days=1)
    head = f"🎬 <b>Cinema BCN · {start:%d/%m}–{end:%d/%m}</b>"
    stats = guide["cinemas"]
    checked = sum(1 for c in stats if c not in guide["unavailable"])
    footer = [f"<i>Fonts verificades: {checked}/{len(stats)} · dades de les {start:%H:%M}</i>"]
    if guide["unavailable"]:
        head += "\n<b>Cobertura parcial</b>"
        footer.append("<b>Sense verificar:</b>")
        footer.extend(f"• {html.escape(_short_text(c, 100))}" for c in guide["unavailable"])
    footer.append("<i>Només hi surten sessions ja publicades per les fonts. El rànquing fa servir només la nota d’IMDb.</i>")
    items = guide["films"]
    if not items:
        summary = ("No he pogut confirmar sessions futures en aquest període." if guide["unavailable"] else
                   "Les fonts verificades no mostren cap sessió futura en aquest període.")
        return _telegram_chunks(head, [[summary], footer])
    take = items[:max(1, top)]
    if any("imdb" in i["scores"] for i in take):
        footer.append('<i>Information courtesy of <a href="https://www.imdb.com">IMDb</a> (https://www.imdb.com). Used with permission.</i>')
    blocks = []
    for idx, item in enumerate(take, 1):
        first = item["sessions"][0]
        url = _web_link(web_guide_url, first, item["title"]) if web_guide_url else ""
        title = _line_link(_short_text(item["title"], 160), url)
        note = ("Sense nota verificada" if item["score"] is None else
                f'{item["score"]:.1f}/10 · {_short_text(item["source"], 80)}')
        rows: dict[tuple, list[str]] = defaultdict(list)
        sessions = _film_sessions(item["sessions"], max(1, max_sessions_per_film))
        for s in sessions:
            dt = datetime.fromisoformat(s["at"])
            rows[(s["cinema"], dt.date(), s["url"])].append(dt.strftime("%H:%M"))
        lines = [f'<b>{idx}. {title}</b> <i>({html.escape(note)})</i>']
        for (cinema, day, url), times in rows.items():
            label = _line_link(_short_text(cinema, 100), url)
            shown_times = sorted(set(times))
            for offset in range(0, len(shown_times), 12):
                time_list = ", ".join(shown_times[offset:offset + 12])
                lines.append(f'{DAYS[day.weekday()]} {day:%d/%m} · {label} · {time_list}')
        if len(item["sessions"]) > len(sessions):
            lines.append(f'<i>+{len(item["sessions"]) - len(sessions)} sessions</i>')
        blocks.append(lines)
    if len(items) > len(take):
        footer.append(f"<i>Selecció de {len(take)} títols amb horari, d’un total de {len(items)}.</i>")
    return _telegram_chunks(head, [*blocks, footer])
