"""SQLite-backed deterministic cache, saved report store, and source health registry."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from area_engine.store.feature_schema import AreaReport, SourceHealth


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def make_cache_key(lat: float, lon: float, source: str, dataset_version: str, extra: str = "") -> str:
    """Deterministic cache key using rounded coordinates (5 decimals ~ 1.1 m)."""
    base = f"{round(lat, 5):.5f}:{round(lon, 5):.5f}:{source}:{dataset_version}"
    if extra:
        base = f"{base}:{extra}"
    return base


def make_report_id(lat: float, lon: float, profile: str, rules_version: str, engine_version: str) -> str:
    """Deterministic report ID for identical inputs and versions."""
    raw = f"{round(lat, 5):.5f}:{round(lon, 5):.5f}:{profile}:{rules_version}:{engine_version}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class CacheStore:
    """Thread-safe SQLite store for collector results, saved reports, and source health."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS collector_cache (
                    cache_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS saved_reports (
                    report_id TEXT PRIMARY KEY,
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    profile TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS source_health (
                    source_name TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    last_success_at TEXT,
                    last_error_at TEXT,
                    last_error TEXT,
                    dataset_date TEXT
                )
                """
            )
            conn.commit()

    def get(self, cache_key: str) -> Optional[dict[str, Any]]:
        """Return cached payload dict if present and not expired, else None."""
        now_iso = _iso(_utc_now())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json, expires_at FROM collector_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            if row["expires_at"] < now_iso:
                return None
            return json.loads(row["payload_json"])

    def set(
        self,
        cache_key: str,
        source: str,
        dataset_version: str,
        payload: dict[str, Any],
        status: str,
        ttl_seconds: int,
    ) -> None:
        """Persist a collector result (or brief failure record) in SQLite."""
        now = _utc_now()
        expires = now + timedelta(seconds=max(1, ttl_seconds))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO collector_cache
                    (cache_key, source, dataset_version, payload_json, status, fetched_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    source,
                    dataset_version,
                    json.dumps(payload, ensure_ascii=False),
                    status,
                    _iso(now),
                    _iso(expires),
                ),
            )
            conn.commit()

    def save_report(self, report: AreaReport) -> None:
        """Save a generated AreaReport verbatim for exact retrieval by report_id."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO saved_reports
                    (report_id, lat, lon, profile, report_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    report.report_id,
                    report.lat,
                    report.lon,
                    report.profile,
                    report.model_dump_json(),
                    report.created_at,
                ),
            )
            conn.commit()

    def get_report(self, report_id: str) -> Optional[AreaReport]:
        """Retrieve a previously saved AreaReport by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM saved_reports WHERE report_id = ?",
                (report_id,),
            ).fetchone()
            if row is None:
                return None
            return AreaReport.model_validate_json(row["report_json"])

    def record_source_health(
        self,
        source_name: str,
        status: str,
        dataset_date: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update operational health for a data source."""
        now_iso = _iso(_utc_now())
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT last_success_at, last_error_at, last_error, dataset_date FROM source_health WHERE source_name = ?",
                (source_name,),
            ).fetchone()

            last_success = now_iso if status == "ok" else (existing["last_success_at"] if existing else None)
            last_err_at = now_iso if status in ("error", "degraded") else (existing["last_error_at"] if existing else None)
            last_err = error if error is not None else (existing["last_error"] if existing else None)
            ds_date = dataset_date if dataset_date is not None else (existing["dataset_date"] if existing else None)

            conn.execute(
                """
                INSERT OR REPLACE INTO source_health
                    (source_name, status, last_success_at, last_error_at, last_error, dataset_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (source_name, status, last_success, last_err_at, last_err, ds_date),
            )
            conn.commit()

    def list_source_health(self) -> list[SourceHealth]:
        """Return health records for all recorded sources."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM source_health ORDER BY source_name").fetchall()
            return [
                SourceHealth(
                    source_name=r["source_name"],
                    status=r["status"],
                    last_success_at=r["last_success_at"],
                    last_error_at=r["last_error_at"],
                    last_error=r["last_error"],
                    dataset_date=r["dataset_date"],
                )
                for r in rows
            ]
