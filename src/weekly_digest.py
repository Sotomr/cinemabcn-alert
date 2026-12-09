"""A short, forward-looking cinema guide; ratings never gate session visibility."""
from __future__ import annotations

import html
import re
from collections import defaultdict
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode, urlsplit
from zoneinfo import ZoneInfo

from models import Film
from imdb_identity import film_identity_hint, title_key
from ratings import SCORE_WEIGHTS, imdb_id, rating_summary
from utils import film_title_dedupe_key

DAYS = ("dl.", "dt.", "dc.", "dj.", "dv.", "ds.", "dg.")
RATING_LABELS = {
    frozenset({"imdb","tmdb"}): "IMDb 70% + TMDb 30%",
    frozenset({"imdb"}): "Només IMDb",
    frozenset({"tmdb"}): "Només TMDb",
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
        "filmin": {"label": "Filmin", "exact": False, "url":
                   "https://www.filmin.es/busqueda/texto/" + quote(term, safe="")},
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
    except (TypeError, ValueError):
        return None


def build_guide(
    films: list[Film],
    unavailable: dict[str, str],
    configured: list[str],
    now: datetime,
    *,
    complete_week: bool = False,
) -> dict:
    start, end = seven_days(now) if complete_week else window(now)
    groups: dict[tuple, dict] = {}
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
        score = summary.score if summary else None
        scores = summary.scores if summary else {}
        source = RATING_LABELS.get(frozenset(scores), "")
        source_count = len(scores)
        weights = dict(SCORE_WEIGHTS) if source_count == 2 else {}
        # A known conflict never absorbs an unidentified showing. Exact title
        # fallback is allowed only when the observed identities and years agree.
        ambiguous = len(identities[normalized]) > 1 or len(years[normalized]) > 1
        if not identifier and not ambiguous and identities[normalized]:
            identifier = next(iter(identities[normalized]))
        key = ("id", identifier) if identifier else (
            "title", normalized, year if ambiguous else None,
            film.cinema if (ambiguous and year is None) or len(normalized) < 4 else "",
        )
        item = groups.setdefault(key, dict(title=title, score=score, source=source,
                                            source_count=source_count, scores=scores, weights=weights,
                                            imdb_id=identifier, year=year, aliases=[],
                                            links=film_links(title, identifier), sessions=[]))
        if item["title"] != title and title not in item["aliases"]:
            item["aliases"].append(title)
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
        for show, epoch in times:
            if epoch is None or not start <= epoch < end:
                continue
            stamp = epoch.isoformat()
            dedupe = (key, film.cinema, stamp, show.language or "", show.room or "")
            if dedupe in unique_sessions:
                continue
            unique_sessions.add(dedupe)
            counts[film.cinema] = counts.get(film.cinema, 0) + 1
            item["sessions"].append(dict(cinema=film.cinema, at=stamp, url=qualified_url(film.url),
                                         language=show.language, room=show.room, source=film.source_section))
    items = list(groups.values())
    for item in items:
        item["sessions"].sort(key=lambda s: (s["at"], s["cinema"]))
    items.sort(key=lambda i: (i["score"] is None, -(i["score"] or 0), -i["source_count"],
                              i["sessions"][0]["at"], i["title"].casefold()))
    return dict(as_of=now.isoformat(), start=start.isoformat(), before=end.isoformat(), cinemas=counts,
                unavailable=unavailable, films=items)


def _line_link(label: str, url: str) -> str:
    safe = qualified_url(url)
    return f'<a href="{html.escape(safe, quote=True)}">{html.escape(label)}</a>' if safe else html.escape(label)


def telegram_guide(guide: dict, top: int = 6, max_sessions_per_film: int = 12) -> list[str]:
    start = datetime.fromisoformat(guide["as_of"])
    end = datetime.fromisoformat(guide["before"]) - timedelta(days=1)
    head = f"🎬 <b>Cinema BCN · {start:%d/%m}–{end:%d/%m}</b>"
    stats = guide["cinemas"]
    checked = sum(1 for c in stats if c not in guide["unavailable"])
    footer = f"<i>Fonts verificades: {checked}/{len(stats)} · dades de les {start:%H:%M}</i>"
    if guide["unavailable"]:
        footer += "\n<b>Sense verificar:</b> " + ", ".join(
            html.escape(c) for c in guide["unavailable"]
        )
    footer += "\n<i>Només hi surten sessions ja publicades per les fonts. Mitjana de 70% IMDb i 30% TMDb quan hi ha les dues notes. Amb una sola font, es mostra aquella nota.</i>"
    items = guide["films"]
    if not items:
        return [head + "\n\nNo he pogut confirmar sessions futures en aquest període.\n\n" + footer]
    take = items[:max(1, top)]
    if any("imdb" in i["scores"] for i in take):
        footer += '\n<i>Information courtesy of <a href="https://www.imdb.com">IMDb</a> (https://www.imdb.com). Used with permission.</i>'
    blocks = []
    for idx, item in enumerate(take, 1):
        title = html.escape(item["title"][:160])
        note = ("Sense nota verificada" if item["score"] is None else
                f'{item["score"]:.1f}/10 · {item["source"]}')
        rows: dict[tuple, list[str]] = defaultdict(list)
        cap = max(1, max_sessions_per_film)
        for s in item["sessions"][:cap]:
            dt = datetime.fromisoformat(s["at"])
            rows[(s["cinema"], dt.date(), s["url"])].append(dt.strftime("%H:%M"))
        lines = [f'<b>{idx}. {title}</b> <i>({html.escape(note)})</i>']
        for (cinema, day, url), times in rows.items():
            lines.append(f'{DAYS[day.weekday()]} {day:%d/%m} · {_line_link(cinema, url)} '
                         f'· {", ".join(sorted(set(times)))}')
        if len(item["sessions"]) > cap:
            more = _line_link("Cartelleres", item["sessions"][0]["url"])
            lines.append(f'<i>+{len(item["sessions"]) - cap} sessions · {more}</i>')
        blocks.append("\n".join(lines))
    if len(items) > len(take):
        footer += f"\n<i>Selecció de {len(take)} títols amb horari, d’un total de {len(items)}.</i>"
    # Split on film/line boundaries so escaping and anchors remain intact.
    messages: list[str] = []
    buf = head
    for block in [*blocks, footer]:
        if len(buf) + len(block) + 2 <= 3800:
            buf += "\n\n" + block
        else:
            messages.append(buf)
            buf = head
            for line in block.splitlines():
                if len(buf) + len(line) + 2 > 3800:
                    messages.append(buf)
                    buf = head
                buf += "\n" + line
    messages.append(buf)
    return messages
