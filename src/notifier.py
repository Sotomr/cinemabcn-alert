from __future__ import annotations

import html
import logging
from typing import Iterable, List

import requests

from classifiers import (
    PRIMARY_NEW_ON_BOARD,
    PRIMARY_RELEASE_WEEK,
    PRIMARY_SPECIAL_EVENT,
)
from models import Film

logger = logging.getLogger(__name__)

TELEGRAM_MAX = 3900  # margen bajo el límite 4096

_LABEL = {
    PRIMARY_RELEASE_WEEK: "Estrena",
    PRIMARY_NEW_ON_BOARD: "Nova",
    PRIMARY_SPECIAL_EVENT: "Especial",
}


def require_private_chat(token: str, chat_id: str) -> None:
    """Never send a personal digest to a group, channel, or unexpected chat."""
    response = requests.post(
        f"https://api.telegram.org/bot{token}/getChat",
        json={"chat_id": chat_id},
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    chat = payload.get("result") or {}
    if not payload.get("ok") or chat.get("type") != "private" or str(chat.get("id")) != chat_id:
        raise ValueError("Telegram destination is not the configured private chat")


def send_telegram_message(token: str, chat_id: str, text: str) -> None:
    """Compatibilidad: un solo bloque de texto (puede partirse por longitud)."""
    send_telegram_messages(token, chat_id, _chunk_text(text, TELEGRAM_MAX))


def send_telegram_messages(token: str, chat_id: str, parts: List[str]) -> None:
    """Envía uno o varios mensajes (p. ej. secciones del digest ya acotadas)."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for i, chunk in enumerate(parts):
        if not chunk.strip():
            continue
        payload = {
            "chat_id": chat_id,
            "text": chunk.strip(),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        r = requests.post(url, json=payload, timeout=30)
        r.raise_for_status()
        if r.json().get("ok") is not True:
            raise RuntimeError("Telegram did not confirm delivery")
        logger.info(
            "Telegram parte %s/%s (%s caracteres)",
            i + 1,
            len(parts),
            len(chunk),
        )


def _chunk_text(text: str, max_len: int) -> List[str]:
    text = text.strip()
    if len(text) <= max_len:
        return [text]
    parts: List[str] = []
    rest = text
    while rest:
        if len(rest) <= max_len:
            parts.append(rest)
            break
        cut = rest.rfind("\n", 0, max_len)
        if cut < max_len // 2:
            cut = max_len
        parts.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return parts


def format_alert_html(
    grouped: dict[str, list[tuple[Film, str]]],
    *,
    failures: list[str],
    first_run: bool,
) -> str:
    lines: List[str] = [
        "🎬 <b>Alertes cinèfiles a Barcelona</b>",
        "",
    ]
    if first_run:
        lines.extend(
            [
                "<i>Primera execució: instantània desada. "
                "Les properes execucions avisaran només de novetats.</i>",
                "",
            ]
        )

    if not first_run and not grouped and not failures:
        lines.append("Sense novetats destacades aquest cop.")
    else:
        for cinema in sorted(grouped.keys()):
            lines.append(f"<b>{html.escape(cinema)}</b>")
            for film, primary in grouped[cinema]:
                label = _LABEL.get(primary, primary)
                title = html.escape(film.title)
                lines.append(f"  • [{label}] {title}")
            lines.append("")

    if failures:
        lines.append("<b>Scrapers amb error</b>")
        for f in failures:
            lines.append(f"  • {html.escape(f)}")
    return "\n".join(lines).strip()
