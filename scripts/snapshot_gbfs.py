"""Guarda un snapshot de Ecobici GBFS (es): station_status + system_alerts.

Cada corrida produce un par consistente con el mismo timestamp UTC:
    data/snapshots/station_status_<YYYYMMDDTHHMMSSZ>.json
    data/snapshots/system_alerts_<YYYYMMDDTHHMMSSZ>.json

Uso:
    .venv/bin/python scripts/snapshot_gbfs.py

Código de salida: 0 si guardó el par, 1 si no guardó nada.
"""

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
SNAP_DIR = ROOT / "data" / "snapshots"

GBFS_URL = "https://gbfs.mex.lyftbikes.com/gbfs/gbfs.json"
LANG = "es"
# feed -> llave de la lista que debe existir dentro de "data"
FEEDS = {"station_status": "stations", "system_alerts": "alerts"}

TIMEOUT = 10          # segundos máximos esperando al servidor
MIN_INTERVAL = 60     # segundos mínimos entre llamadas al MISMO feed
MAX_FEED_GAP_S = 30   # diferencia máxima esperada entre last_updated de los feeds del par
STAMP_FMT = "%Y%m%dT%H%M%SZ"
TZ_CDMX = ZoneInfo("America/Mexico_City")


def atomic_write(path: Path, content: bytes) -> None:
    """Escribe a un temporal en la misma carpeta y lo renombra: o queda completo o no queda."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)   # mkstemp crea con 0600; se dejan permisos normales de lectura
        os.replace(tmp, path)  # atómico dentro del mismo sistema de archivos
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def feed_urls() -> dict[str, str]:
    """URLs de los feeds según el índice GBFS más reciente en data/raw (lo descarga si no hay)."""
    saved = sorted(RAW_DIR.glob("gbfs_*.json"))
    if saved:
        index = json.loads(saved[-1].read_text(encoding="utf-8"))
    else:
        resp = requests.get(GBFS_URL, timeout=TIMEOUT)
        resp.raise_for_status()
        index = resp.json()
        stamp = datetime.now(timezone.utc).strftime(STAMP_FMT)
        atomic_write(RAW_DIR / f"gbfs_{stamp}.json", resp.content)
    return {f["name"]: f["url"] for f in index["data"][LANG]["feeds"]}


def seconds_since_last_snapshot(name: str, now: datetime) -> float | None:
    """Antigüedad del snapshot más reciente de un feed, leída del timestamp en su nombre."""
    saved = sorted(SNAP_DIR.glob(f"{name}_*.json"))
    if not saved:
        return None
    stamp = saved[-1].stem.removeprefix(f"{name}_")
    last = datetime.strptime(stamp, STAMP_FMT).replace(tzinfo=timezone.utc)
    return (now - last).total_seconds()


def download(name: str, url: str, list_key: str) -> tuple[bytes, dict]:
    """Descarga un feed y valida su estructura mínima. Devuelve (bytes crudos, JSON parseado)."""
    resp = requests.get(url, timeout=TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()  # ValueError si no es JSON
    if not isinstance(payload.get("last_updated"), int):
        raise ValueError(f"{name}: falta 'last_updated' entero")
    if not isinstance(payload.get("data", {}).get(list_key), list):
        raise ValueError(f"{name}: falta la lista data.{list_key}")
    return resp.content, payload


def main() -> int:
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    stamp = now.strftime(STAMP_FMT)  # un solo timestamp para todo el par

    for name in FEEDS:
        age = seconds_since_last_snapshot(name, now)
        if age is not None and age < MIN_INTERVAL:
            print(f"ERROR: '{name}' se guardó hace {age:.0f} s (< {MIN_INTERVAL} s). "
                  "Espera antes de volver a correr.", file=sys.stderr)
            return 1

    # 1) Descargar y validar todo antes de escribir nada
    try:
        urls = feed_urls()
        results = {name: download(name, urls[name], key) for name, key in FEEDS.items()}
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"ERROR: no se guardó nada: {e}", file=sys.stderr)
        return 1

    # 2) Coherencia temporal del par (aviso, no error)
    lus = {name: payload["last_updated"] for name, (_, payload) in results.items()}
    gap = max(lus.values()) - min(lus.values())
    if gap > MAX_FEED_GAP_S:
        print(f"AVISO: los feeds difieren {gap} s en last_updated: {lus}", file=sys.stderr)

    # 3) Escribir el par
    for name, (content, payload) in results.items():
        path = SNAP_DIR / f"{name}_{stamp}.json"
        atomic_write(path, content)
        n = len(payload["data"][FEEDS[name]])
        lu_cdmx = datetime.fromtimestamp(payload["last_updated"], tz=TZ_CDMX)
        print(f"{path.relative_to(ROOT)}  {FEEDS[name]}={n}  last_updated={lu_cdmx:%Y-%m-%d %H:%M:%S %z}")

    print(f"Diferencia last_updated entre feeds: {gap} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
