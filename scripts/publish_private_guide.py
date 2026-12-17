"""Publish only the generated guide to a provisioned, private R2 bucket.

This helper never deploys to Sites. The owner-private Site can retrieve the
same object using a separate bucket-scoped read-only credential. Configure no
public bucket endpoint, custom domain, or unauthenticated access policy.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
OBJECT_KEY = "guide.json"
MAX_GUIDE_BYTES = 5 * 1024 * 1024


def validate_guide(path: Path, now: datetime) -> None:
    with path.open("rb") as stream:
        raw = stream.read(MAX_GUIDE_BYTES + 1)
    if len(raw) > MAX_GUIDE_BYTES:
        raise ValueError("La guia supera el límit de mida.")
    guide = json.loads(raw)
    if not isinstance(guide, dict) or not isinstance(guide.get("films"), list):
        raise ValueError("La guia no inclou la llista de pel·lícules.")
    if not all(isinstance(guide.get(key), dict) for key in ("cinemas", "unavailable")):
        raise ValueError("La guia no inclou l'estat de cobertura.")
    as_of, start, before = (datetime.fromisoformat(guide[key]) for key in ("as_of", "start", "before"))
    if any(value.utcoffset() is None for value in (as_of, start, before)):
        raise ValueError("Cal indicar la zona horària.")
    if not -timedelta(minutes=5) <= now - as_of <= timedelta(hours=2):
        raise ValueError("La guia no es va generar en aquesta execució.")
    start_date, before_date = (value.astimezone(MADRID).date() for value in (start, before))
    if start_date != as_of.astimezone(MADRID).date() or before_date - start_date != timedelta(days=7):
        raise ValueError("La guia no cobreix set dies a partir d'avui.")


def publish(path: Path, account: str, bucket: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{32}", account):
        raise ValueError("Identificador de compte R2 no vàlid.")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61})[a-z0-9]", bucket):
        raise ValueError("Nom de bucket R2 no vàlid.")
    # Read credentials from env, never arguments or the public workflow log.
    if not all(os.getenv(name) for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")):
        raise ValueError("Falta la credencial d'escriptura del bucket privat.")
    proc = subprocess.run(
        [
            "aws", "s3api", "put-object",
            "--endpoint-url", f"https://{account}.r2.cloudflarestorage.com",
            "--region", "auto", "--bucket", bucket, "--key", OBJECT_KEY,
            "--content-type", "application/json; charset=utf-8",
            "--cache-control", "private, no-store", "--body", str(path.resolve()),
            "--no-cli-pager",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False,
        env={**os.environ, "AWS_EC2_METADATA_DISABLED": "true"},
    )
    if proc.returncode:
        raise RuntimeError("No s'ha pogut escriure la guia al bucket privat.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guide", type=Path, required=True)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    try:
        validate_guide(args.guide, datetime.now(timezone.utc))
    except (OSError, KeyError, TypeError, ValueError):
        parser.exit(1, "La guia no és vàlida, no és recent o no cobreix els set dies esperats.\n")
    if args.validate_only:
        print("Guia vàlida. No s'ha publicat res.")
        return
    try:
        publish(args.guide, os.getenv("CINEMA_GUIDE_R2_ACCOUNT", ""), os.getenv("CINEMA_GUIDE_R2_BUCKET", ""))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        parser.exit(1, "No s'ha publicat la guia al bucket privat.\n")
    print("Guia actualitzada al bucket privat.")


if __name__ == "__main__":
    main()
