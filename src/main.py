from __future__ import annotations

import argparse
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from config import load_settings
from models import Film
from notifier import require_private_chat, send_telegram_messages
from ratings import enrich_films_with_external_ratings, identify_films_with_imdb
from scrapers.cartelera_cines import CarteleraCinesScraper
from scrapers.filmoteca import FilmotecaScraper
from scrapers.girona import GironaScraper
from scrapers.phenomena import PhenomenaScraper
from scrapers.zumzeig import ZumzeigScraper
from storage import load_snapshot
from tmdb_ratings import enrich_films_with_ratings
from weekly_digest import build_guide, session_time, telegram_guide, seven_days

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("cinema_alert")
CORE_CINEMAS = ("Verdi", "Mooby Balmes")
TELEGRAM_WEEKDAYS = {0, 3}


def _fetch(scraper) -> tuple[str, list[Film], str | None]:
    name = scraper.cinema_name
    try:
        films = scraper.fetch()
        if not films or not any(f.shows for f in films):
            return name, [], "no s’han pogut verificar horaris"
        return name, films, None
    except Exception as exc:
        # Do not echo provider request URLs or tokens into the user-visible digest.
        logger.warning("%s: %s", name, type(exc).__name__)
        return name, [], "no s’han pogut verificar horaris"


def main() -> int:
    parser = argparse.ArgumentParser(description="Properes sessions de cinema de Barcelona")
    parser.add_argument("--from-snapshot", type=Path, help="Previsualització local, sense xarxa ni enviaments")
    parser.add_argument("--at", help="Rellotge ISO 8601 per reproduir un snapshot")
    parser.add_argument("--ratings-data", type=Path, help="Carpeta privada de datasets IMDb i CSV de notes")
    parser.add_argument("--output", type=Path, default=Path("data/run"))
    parser.add_argument("--verify-telegram", action="store_true", help="Verifica el destí privat sense enviar cap missatge")
    parser.add_argument("--scheduled", action="store_true", help="Enviament només dilluns i dijous")
    args = parser.parse_args()
    settings = load_settings()
    if args.verify_telegram:
        if not settings.telegram_bot_token or not settings.telegram_chat_id:
            logger.error("Falten les credencials de Telegram.")
            return 1
        try:
            require_private_chat(settings.telegram_bot_token, settings.telegram_chat_id)
        except Exception as exc:
            logger.error("No s’ha verificat el destí privat de Telegram (%s).", type(exc).__name__)
            return 1
        logger.info("Destí privat de Telegram verificat. No s’ha enviat res.")
        return 0
    tz = ZoneInfo(settings.timezone)
    if args.at:
        supplied = datetime.fromisoformat(args.at)
        if supplied.tzinfo is None:
            parser.error("--at ha d’incloure la zona o el desplaçament horari")
        now = supplied.astimezone(tz)
    else:
        now = datetime.now(tz)
    if args.at and not args.from_snapshot:
        parser.error("--at es reserva per a previsualitzacions amb --from-snapshot")
    week_start, week_end = seven_days(now)
    options = dict(start=week_start.date(), end=(week_end - timedelta(days=1)).date())
    scrapers = [CarteleraCinesScraper("Verdi", **options), PhenomenaScraper(),
                CarteleraCinesScraper("Mooby Balmes", **options), FilmotecaScraper(**options), ZumzeigScraper(), GironaScraper(**options)]
    configured = [s.cinema_name for s in scrapers]
    unavailable: dict[str, str] = {}
    films: list[Film] = []
    if args.from_snapshot:
        snapshot = load_snapshot(args.from_snapshot)
        if not snapshot:
            parser.error("No s’ha pogut llegir el snapshot")
        films = [f for f in snapshot.films if f.cinema in configured]
        observed = {f.cinema for f in films if f.shows}
        unavailable = {name: "sense dades al snapshot" for name in configured if name not in observed}
    else:
        with ThreadPoolExecutor(max_workers=len(scrapers)) as pool:
            for name, result, why in pool.map(_fetch, scrapers):
                if why:
                    unavailable[name] = why
                films.extend(result)
    target = [f for f in films if any(
        t is not None and week_start <= t < week_end
        for t in (session_time(s.datetime, now) for s in f.shows)
    )]
    ratings_data = args.ratings_data or settings.data_dir
    if not args.from_snapshot or args.ratings_data:
        identify_films_with_imdb(target, data_dir=ratings_data)
    if not args.from_snapshot:
        enrich_films_with_ratings(
            target, settings.tmdb_api_key, data_dir=settings.data_dir,
            max_films=settings.tmdb_max_films, min_votes=settings.tmdb_min_votes, collect_scores=False,
        )
    if not args.from_snapshot or args.ratings_data:
        enrich_films_with_external_ratings(target, data_dir=ratings_data, resolve_ids=False)

    guide = build_guide(films, unavailable, configured, now, complete_week=True)
    digest = build_guide(films, unavailable, configured, now)
    parts = telegram_guide(digest, top=min(10, max(1, settings.digest_global_top)))
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "guide.json").write_text(json.dumps(guide, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output / "telegram-preview.txt").write_text("\n\n-----\n\n".join(parts) + "\n", encoding="utf-8")
    logger.info("Cobertura: %s; sense verificar: %s", guide["cinemas"], list(unavailable))
    if args.from_snapshot or settings.skip_telegram or settings.dry_run or (args.scheduled and now.weekday() not in TELEGRAM_WEEKDAYS):
        for part in parts:
            print(part)
        return 0
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        logger.error("Falta configurar TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID; no s'ha enviat res.")
        return 1
    missing_core = [name for name in CORE_CINEMAS if name in unavailable or not digest["cinemas"].get(name)]
    if missing_core:
        parts = ["🎬 <b>Cartellera BCN · verificació incompleta</b>\n\n"
                 "No s’han pogut verificar: " + ", ".join(missing_core) +
                 ". No s’envia el rànquing com si fos complet."]
    try:
        require_private_chat(settings.telegram_bot_token, settings.telegram_chat_id)
        send_telegram_messages(settings.telegram_bot_token, settings.telegram_chat_id, parts)
    except Exception as exc:
        # requests HTTP errors may contain the Telegram token in their URL.
        logger.error("No s'ha pogut enviar el resum (%s).", type(exc).__name__)
        return 1
    if missing_core:
        logger.error("Fonts imprescindibles no verificades: %s", missing_core)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
