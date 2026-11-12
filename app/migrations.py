"""Additive, versioned SQLite migrations for existing VietSub Flow databases."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


SCHEMA_VERSION = 4


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def backup_before_migration(path: Path) -> Path | None:
    """Use SQLite's online backup API, including committed WAL contents."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    destination = backup_dir / f"{path.stem}-schema-v{SCHEMA_VERSION}-{stamp}.sqlite3"
    source = sqlite3.connect(path)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
        result = target.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"SQLite backup integrity check failed: {result}")
    finally:
        target.close()
        source.close()
    return destination


def migrate(connection: sqlite3.Connection, path: Path, *, backed_up: bool = False) -> None:
    current = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if current > SCHEMA_VERSION:
        raise RuntimeError(f"Database schema {current} is newer than this application ({SCHEMA_VERSION}).")
    if current == SCHEMA_VERSION:
        return
    if not backed_up:
        backup_before_migration(path)
    # Do not use executescript here: it commits implicitly and would prevent an
    # all-or-nothing rollback if any later additive statement fails.
    connection.execute("BEGIN IMMEDIATE")
    try:
        jobs = _columns(connection, "jobs")
        for name, definition in {
            "source_platform": "TEXT NOT NULL DEFAULT 'youtube'",
            "preview_status": "TEXT NOT NULL DEFAULT 'NOT_STARTED'",
            "preview_progress": "REAL NOT NULL DEFAULT 0",
            "preview_path": "TEXT",
            "preview_error": "TEXT",
            "deleted_at": "TEXT",
            "quality_profile": "TEXT NOT NULL DEFAULT 'balanced'",
        }.items():
            if name not in jobs:
                connection.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
        dubbing = _columns(connection, "dubbing_jobs")
        for name, definition in {
            "render_status": "TEXT NOT NULL DEFAULT 'NOT_STARTED'",
            "render_progress": "REAL NOT NULL DEFAULT 0",
            "render_error": "TEXT",
        }.items():
            if name not in dubbing:
                connection.execute(f"ALTER TABLE dubbing_jobs ADD COLUMN {name} {definition}")
        cues = _columns(connection, "cues")
        for name, definition in {
            "speaker_id": "TEXT",
            "qa_status": "TEXT NOT NULL DEFAULT 'UNCHECKED'",
            "qa_warnings": "TEXT NOT NULL DEFAULT '[]'",
            "words_json": "TEXT",
            "manual_translation": "INTEGER NOT NULL DEFAULT 0",
            "translation_unit_id": "TEXT",
            "translation_metadata": "TEXT NOT NULL DEFAULT '{}'",
        }.items():
            if name not in cues:
                connection.execute(f"ALTER TABLE cues ADD COLUMN {name} {definition}")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_jobs_deleted_updated ON jobs(deleted_at, updated_at DESC)")
        connection.execute("CREATE TABLE IF NOT EXISTS speakers (job_id TEXT NOT NULL, speaker_id TEXT NOT NULL, label TEXT NOT NULL, voice TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(job_id, speaker_id), FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE)")
        connection.execute("CREATE TABLE IF NOT EXISTS glossary (id TEXT PRIMARY KEY, name TEXT NOT NULL, source_language TEXT NOT NULL, target_language TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS glossary_terms (id TEXT PRIMARY KEY, glossary_id TEXT NOT NULL, source_term TEXT NOT NULL, preferred_translation TEXT NOT NULL DEFAULT '', do_not_translate INTEGER NOT NULL DEFAULT 0, case_sensitive INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, FOREIGN KEY(glossary_id) REFERENCES glossary(id) ON DELETE CASCADE)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_glossary_terms_glossary ON glossary_terms(glossary_id)")
        connection.execute("CREATE TABLE IF NOT EXISTS translation_memory (cache_key TEXT PRIMARY KEY, source_language TEXT NOT NULL, target_language TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, glossary_hash TEXT NOT NULL, normalized_text TEXT NOT NULL, translated_text TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS job_events (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, stage TEXT NOT NULL, percent REAL NOT NULL, message TEXT, created_at TEXT NOT NULL, FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE)")
        connection.execute("CREATE TABLE IF NOT EXISTS translation_unit_cache (cache_key TEXT PRIMARY KEY, source_language TEXT NOT NULL, target_language TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, glossary_hash TEXT NOT NULL, strategy_version TEXT NOT NULL, context_hash TEXT NOT NULL, source_text TEXT NOT NULL, translated_text TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS job_metrics (job_id TEXT PRIMARY KEY, metrics_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL, FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_cues_translation_unit ON cues(job_id, translation_unit_id)")
        connection.execute("CREATE TABLE IF NOT EXISTS bookmarks (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, timestamp REAL NOT NULL, label TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_bookmarks_job ON bookmarks(job_id, timestamp)")
        connection.execute("CREATE TABLE IF NOT EXISTS saved_phrases (id TEXT PRIMARY KEY, job_id TEXT, source_text TEXT NOT NULL, translated_text TEXT NOT NULL, timestamp REAL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_saved_phrases_created ON saved_phrases(created_at DESC)")
        connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
