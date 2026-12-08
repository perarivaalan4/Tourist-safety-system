"""Server-side OpenStreetMap Overpass client with shared SQLite caching.

The cache is shared by all requests handled by this Flask app instance and
persists across restarts. A local SQLite cache is appropriate for the current
single-instance deployment; use Redis for multi-instance deployments.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
CACHE_TTL_SECONDS = 30 * 60
STALE_TTL_SECONDS = 24 * 60 * 60
REQUEST_TIMEOUT_SECONDS = 30
MAX_ATTEMPTS_PER_ENDPOINT = 2
MAX_RADIUS_METERS = 10000

# Prevent duplicate upstream calls for the same area within this process.
_request_lock = threading.Lock()


class OverpassError(RuntimeError):
    """Raised when no Overpass endpoint can provide valid data."""


def _cache_path():
    from flask import current_app
    path = current_app.config.get("NEARBY_SERVICES_CACHE_PATH")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def _connect():
    connection = sqlite3.connect(_cache_path(), timeout=10)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS nearby_services_cache (
            cache_key TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            fetched_at INTEGER NOT NULL
        )
    """)
    return connection


def _cache_key(lat: float, lon: float, radius: int) -> str:
    # Round coordinates to ~100 m so nearby requests can reuse results.
    raw = f"{lat:.3f}:{lon:.3f}:{radius}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read_cache(key):
    with closing(_connect()) as connection:
        row = connection.execute(
            "SELECT payload, fetched_at FROM nearby_services_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0]), int(row[1])
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_cache(key, elements):
    payload = json.dumps(elements, separators=(",", ":"))
    with closing(_connect()) as connection:
        connection.execute(
            """INSERT INTO nearby_services_cache(cache_key, payload, fetched_at)
               VALUES (?, ?, ?)
               ON CONFLICT(cache_key) DO UPDATE SET
                 payload=excluded.payload, fetched_at=excluded.fetched_at""",
            (key, payload, int(time.time())),
        )
        connection.commit()


def _build_query(lat: float, lon: float, radius: int) -> str:
    service_amenities = "hospital|clinic|doctors|police|atm|fuel"
    return (
        f'[out:json][timeout:25];'
        f'(node(around:{radius},{lat},{lon})[amenity~"^({service_amenities})$"];'
        f'way(around:{radius},{lat},{lon})[amenity~"^({service_amenities})$"];'
        f');out center tags;'
    )


def _fetch_endpoint(endpoint: str, query: str):
    body = urlencode({"data": query}).encode("utf-8")
    request = Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/json",
            "User-Agent": "SAFORA-Tourist-Safety-App/1.0 (OpenStreetMap data client)",
        },
        method="POST",
    )
    with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        status = getattr(response, "status", 200)
        content_type = response.headers.get("Content-Type", "")
        raw = response.read()
    if status < 200 or status >= 300:
        raise OverpassError(f"Overpass returned HTTP {status}")
    # Do not blindly parse HTML error pages as JSON.
    if "json" not in content_type.lower() and not raw.lstrip().startswith((b"{", b"[")):
        raise OverpassError(f"Overpass returned a non-JSON response ({content_type or 'unknown content type'})")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OverpassError("Overpass returned invalid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        raise OverpassError("Overpass response did not contain an elements list")
    return data["elements"]


def _fetch_live(query: str):
    errors = []
    for endpoint in OVERPASS_ENDPOINTS:
        for attempt in range(MAX_ATTEMPTS_PER_ENDPOINT):
            try:
                return _fetch_endpoint(endpoint, query)
            except HTTPError as exc:
                errors.append(f"{endpoint}: HTTP {exc.code}")
                # Retrying rate-limit/server errors immediately is unhelpful.
                if exc.code not in (429, 500, 502, 503, 504):
                    break
            except (URLError, TimeoutError, OSError, OverpassError) as exc:
                errors.append(f"{endpoint}: {exc}")
            if attempt + 1 < MAX_ATTEMPTS_PER_ENDPOINT:
                time.sleep(1.0 * (attempt + 1))
    raise OverpassError("; ".join(errors) or "All Overpass endpoints failed")


def get_nearby_services(lat: float, lon: float, radius: int = 3000):
    """Return (elements, metadata), using fresh cache or stale cache on outage."""
    radius = max(250, min(int(radius), MAX_RADIUS_METERS))
    key = _cache_key(lat, lon, radius)
    cached = _read_cache(key)
    now = int(time.time())

    if cached and now - cached[1] <= CACHE_TTL_SECONDS:
        return cached[0], {"cached": True, "stale": False}

    # Serialize cache-miss work to avoid two simultaneous users hitting Overpass.
    with _request_lock:
        cached = _read_cache(key)
        now = int(time.time())
        if cached and now - cached[1] <= CACHE_TTL_SECONDS:
            return cached[0], {"cached": True, "stale": False}
        try:
            elements = _fetch_live(_build_query(lat, lon, radius))
            _write_cache(key, elements)
            return elements, {"cached": False, "stale": False}
        except OverpassError:
            if cached and now - cached[1] <= STALE_TTL_SECONDS:
                logger.warning("Overpass unavailable; serving stale nearby-services cache")
                return cached[0], {"cached": True, "stale": True}
            raise
