from __future__ import annotations

import re
import subprocess
from abc import ABC, abstractmethod
from typing import List

from models import Film, positive_minutes


def fetch_public_html(url: str, *, timeout: int) -> str:
    # These cinema sites serve their public HTML to curl's default client.
    result = subprocess.run(
        ["curl", "--disable", "--fail", "--silent", "--max-time", str(timeout), "--", url],
        capture_output=True, check=True, timeout=timeout + 1,
    )
    return result.stdout.decode("utf-8", errors="replace")


def minutes_from_text(value: str) -> int | None:
    match = re.fullmatch(r"(\d+)\s*(?:min\.?|minutes?|['′])", value.strip(), re.I)
    return positive_minutes(match[1]) if match else None


def published_runtime(root) -> int | None:
    for label in root.select("th, dt"):
        if label.get_text(strip=True).rstrip(":").casefold() not in {"durada", "duración", "duration", "runtime"}:
            continue
        value = label.find_next_sibling("td" if label.name == "th" else "dd")
        if value:
            return minutes_from_text(value.get_text(strip=True))
    return None


class BaseScraper(ABC):
    cinema_name: str

    @abstractmethod
    def fetch(self) -> List[Film]:
        raise NotImplementedError
