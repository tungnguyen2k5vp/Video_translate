import hashlib
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


PIPELINE_VERSION = os.getenv("PIPELINE_VERSION", "vietsub-flow-v6")
APP_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("TOOL_TRANSLATION_DATA_DIR", APP_ROOT / "data"))
DATABASE_PATH = DATA_DIR / "vietsub-flow.sqlite3"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_hash(*values: object) -> str:
    payload = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class JobStorage:
    """Durable SQLite storage; each operation owns its connection for thread safety."""

    def __init__(self, database_path: Path = DATABASE_PATH) -> None:
        self.database_path = Path(database_path)
        self._schema_lock = threading.Lock()
        self._initialized = False

    def initialize(self) -> None:
        with self._schema_lock:
            if self._initialized:
                return
            self.database_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY,
                        signature TEXT NOT NULL,
                        pipeline_version TEXT NOT NULL,
                        video_id TEXT NOT NULL,
                        video_url TEXT NOT NULL,
                        source_platform TEXT NOT NULL DEFAULT 'youtube',
                        title TEXT,
                        source_language_requested TEXT NOT NULL,
                        source_language TEXT,
                        source_language_name TEXT,
                        target_language TEXT NOT NULL,
                        provider_requested TEXT NOT NULL,
                        provider_used TEXT,
                        auto_transcribe INTEGER NOT NULL,
                        source_kind TEXT,
                        is_generated INTEGER NOT NULL DEFAULT 0,
                        status TEXT NOT NULL,
                        step TEXT NOT NULL,
                        progress REAL NOT NULL DEFAULT 0,
                        completed_segments INTEGER NOT NULL DEFAULT 0,
                        total_segments INTEGER NOT NULL DEFAULT 0,
                        eta_seconds INTEGER,
                        error_code TEXT,
                        error_message TEXT,
                        error_details TEXT,
                        cancel_requested INTEGER NOT NULL DEFAULT 0,
                        export_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
                        export_progress REAL NOT NULL DEFAULT 0,
                        export_path TEXT,
                        export_error TEXT,
                        preview_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
                        preview_progress REAL NOT NULL DEFAULT 0,
                        preview_path TEXT,
                        preview_error TEXT,
                        deleted_at TEXT,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        updated_at TEXT NOT NULL,
                        completed_at TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_jobs_signature ON jobs(signature, status);
                    CREATE INDEX IF NOT EXISTS idx_jobs_updated ON jobs(updated_at DESC);

                    CREATE TABLE IF NOT EXISTS cues (
                        job_id TEXT NOT NULL,
                        cue_index INTEGER NOT NULL,
                        start REAL NOT NULL,
                        duration REAL NOT NULL,
                        original_text TEXT NOT NULL,
                        translated_text TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (job_id, cue_index),
                        FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS transcript_cache (
                        cache_key TEXT PRIMARY KEY,
                        video_id TEXT NOT NULL,
                        source_language TEXT NOT NULL,
                        pipeline_version TEXT NOT NULL,
                        payload TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS translation_cache (
                        cache_key TEXT PRIMARY KEY,
                        source_hash TEXT NOT NULL,
                        source_language TEXT NOT NULL,
                        target_language TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        model TEXT NOT NULL,
                        translated_text TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS dubbing_jobs (
                        id TEXT PRIMARY KEY,
                        signature TEXT NOT NULL,
                        source_job_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        stage TEXT NOT NULL,
                        progress REAL NOT NULL DEFAULT 0,
                        voice TEXT NOT NULL,
                        rate REAL NOT NULL,
                        voice_volume REAL NOT NULL,
                        preserve_background INTEGER NOT NULL DEFAULT 1,
                        original_voice_volume REAL NOT NULL DEFAULT 0.60,
                        include_subtitles INTEGER NOT NULL DEFAULT 1,
                        mode TEXT NOT NULL DEFAULT 'mix',
                        provider TEXT NOT NULL,
                        completed_segments INTEGER NOT NULL DEFAULT 0,
                        total_segments INTEGER NOT NULL DEFAULT 0,
                        error_code TEXT,
                        error_message TEXT,
                        cancel_requested INTEGER NOT NULL DEFAULT 0,
                        output_video_path TEXT,
                        output_subtitled_path TEXT,
                        output_audio_path TEXT,
                        render_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
                        render_progress REAL NOT NULL DEFAULT 0,
                        render_error TEXT,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        updated_at TEXT NOT NULL,
                        completed_at TEXT,
                        FOREIGN KEY (source_job_id) REFERENCES jobs(id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_dubbing_source_updated
                        ON dubbing_jobs(source_job_id, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_dubbing_signature ON dubbing_jobs(signature, status);

                    CREATE TABLE IF NOT EXISTS dubbing_segments (
                        dubbing_id TEXT NOT NULL,
                        cue_index INTEGER NOT NULL,
                        start REAL NOT NULL,
                        duration REAL NOT NULL,
                        speech_text TEXT NOT NULL,
                        voice TEXT NOT NULL,
                        requested_rate REAL NOT NULL,
                        audio_path TEXT,
                        audio_duration REAL,
                        tempo REAL NOT NULL DEFAULT 1,
                        scheduled_start REAL,
                        scheduled_duration REAL,
                        status TEXT NOT NULL DEFAULT 'PENDING',
                        error_message TEXT,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (dubbing_id, cue_index),
                        FOREIGN KEY (dubbing_id) REFERENCES dubbing_jobs(id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS tts_cache (
                        cache_key TEXT PRIMARY KEY,
                        provider TEXT NOT NULL,
                        voice TEXT NOT NULL,
                        rate REAL NOT NULL,
                        speech_text TEXT NOT NULL,
                        audio_path TEXT NOT NULL,
                        duration REAL NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    """
                )
                columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(jobs)").fetchall()
                }
                if "source_platform" not in columns:
                    connection.execute(
                        "ALTER TABLE jobs ADD COLUMN source_platform TEXT NOT NULL DEFAULT 'youtube'"
                    )
                migrations = {
                    "preview_status": "ALTER TABLE jobs ADD COLUMN preview_status TEXT NOT NULL DEFAULT 'NOT_STARTED'",
                    "preview_progress": "ALTER TABLE jobs ADD COLUMN preview_progress REAL NOT NULL DEFAULT 0",
                    "preview_path": "ALTER TABLE jobs ADD COLUMN preview_path TEXT",
                "preview_error": "ALTER TABLE jobs ADD COLUMN preview_error TEXT",
                "deleted_at": "ALTER TABLE jobs ADD COLUMN deleted_at TEXT",
                }
                for column, statement in migrations.items():
                    if column not in columns:
                        connection.execute(statement)
                dubbing_columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(dubbing_jobs)").fetchall()
                }
                dubbing_migrations = {
                    "render_status": "ALTER TABLE dubbing_jobs ADD COLUMN render_status TEXT NOT NULL DEFAULT 'NOT_STARTED'",
                    "render_progress": "ALTER TABLE dubbing_jobs ADD COLUMN render_progress REAL NOT NULL DEFAULT 0",
                    "render_error": "ALTER TABLE dubbing_jobs ADD COLUMN render_error TEXT",
                }
                for column, statement in dubbing_migrations.items():
                    if column not in dubbing_columns:
                        connection.execute(statement)
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_jobs_deleted_updated ON jobs(deleted_at, updated_at DESC)"
                )
            self._initialized = True

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(
            self.database_path,
            timeout=30,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def recover_interrupted_jobs(self) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE jobs
                SET status = 'PAUSED', step = 'PAUSED', updated_at = ?,
                    error_code = 'server_restarted',
                    error_message = 'Máy chủ đã khởi động lại. Bạn có thể tiếp tục phiên dịch này.'
                WHERE status IN ('QUEUED', 'RUNNING', 'CANCELLING')
                """,
                (now,),
            )
            connection.execute(
                """
                UPDATE jobs
                SET export_status = 'FAILED', export_error = ?, updated_at = ?
                WHERE export_status IN ('QUEUED', 'RUNNING')
                """,
                ("Xuất video bị gián đoạn khi máy chủ khởi động lại.", now),
            )
            connection.execute(
                """
                UPDATE jobs
                SET preview_status = 'FAILED', preview_error = ?, updated_at = ?
                WHERE preview_status IN ('QUEUED', 'RUNNING')
                """,
                ("Bản xem nhanh bị gián đoạn khi máy chủ khởi động lại.", now),
            )
            connection.execute(
                """
                UPDATE dubbing_jobs
                SET status = 'FAILED', stage = 'FAILED', error_code = 'server_restarted',
                    error_message = 'Lồng tiếng bị gián đoạn khi máy chủ khởi động lại. Hãy tạo lại tác vụ; các đoạn TTS đã cache sẽ được dùng lại.',
                    updated_at = ?
                WHERE status IN ('QUEUED', 'RUNNING', 'CANCELLING')
                """,
                (now,),
            )
            connection.execute(
                """
                UPDATE dubbing_jobs
                SET render_status = 'FAILED', render_error = ?, updated_at = ?
                WHERE render_status IN ('QUEUED', 'RUNNING')
                """,
                ("Xuất video lồng tiếng bị gián đoạn khi máy chủ khởi động lại.", now),
            )

    def create_job(
        self,
        *,
        signature: str,
        video_id: str,
        video_url: str,
        source_language: str,
        target_language: str,
        provider: str,
        auto_transcribe: bool,
        source_platform: str = "youtube",
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO jobs (
                    id, signature, pipeline_version, video_id, video_url, source_platform,
                    source_language_requested, target_language, provider_requested,
                    auto_transcribe, status, step, progress, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', 'VALIDATING_SOURCE', 0, ?, ?)
                """,
                (
                    job_id,
                    signature,
                    PIPELINE_VERSION,
                    video_id,
                    video_url,
                    source_platform,
                    source_language,
                    target_language,
                    provider,
                    int(auto_transcribe),
                    now,
                    now,
                ),
            )
        return self.get_job(job_id)

    def find_reusable_job(self, signature: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM jobs
                WHERE signature = ? AND deleted_at IS NULL
                  AND status IN ('QUEUED', 'RUNNING', 'PAUSED', 'COMPLETED')
                ORDER BY CASE status WHEN 'COMPLETED' THEN 0 WHEN 'RUNNING' THEN 1 ELSE 2 END,
                         updated_at DESC
                LIMIT 1
                """,
                (signature,),
            ).fetchone()
        return self._job_from_row(row) if row else None

    def update_job(self, job_id: str, **fields: Any) -> None:
        allowed = {
            "title", "video_id", "source_platform", "source_language", "source_language_name", "provider_used",
            "source_kind", "is_generated", "status", "step", "progress",
            "completed_segments", "total_segments", "eta_seconds", "error_code",
            "error_message", "error_details", "cancel_requested", "export_status",
            "export_progress", "export_path", "export_error", "started_at",
            "completed_at", "preview_status", "preview_progress", "preview_path",
            "preview_error", "deleted_at",
        }
        values: list[Any] = []
        assignments: list[str] = []
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError(f"Unsupported job field: {key}")
            if key == "error_details" and value is not None:
                value = json.dumps(value, ensure_ascii=False)
            if key in {"is_generated", "cancel_requested"} and value is not None:
                value = int(bool(value))
            assignments.append(f"{key} = ?")
            values.append(value)
        if not assignments:
            return
        assignments.append("updated_at = ?")
        values.extend([utc_now(), job_id])
        with self._connect() as connection:
            connection.execute(
                f"UPDATE jobs SET {', '.join(assignments)} WHERE id = ?",
                values,
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job_from_row(row) if row else None

    def list_jobs(self, limit: int = 50, *, deleted: bool = False) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM jobs
                WHERE (deleted_at IS NOT NULL AND ? = 1)
                   OR (deleted_at IS NULL AND ? = 0)
                ORDER BY updated_at DESC LIMIT ?
                """,
                (int(bool(deleted)), int(bool(deleted)), safe_limit),
            ).fetchall()
        return [self._job_from_row(row) for row in rows]

    def soft_delete_job(self, job_id: str) -> dict[str, Any] | None:
        job = self.get_job(job_id)
        if not job:
            return None
        if not job.get("deleted_at"):
            self.update_job(job_id, deleted_at=utc_now())
        return self.get_job(job_id)

    def restore_job(self, job_id: str) -> dict[str, Any] | None:
        job = self.get_job(job_id)
        if not job:
            return None
        if job.get("deleted_at"):
            self.update_job(job_id, deleted_at=None)
        return self.get_job(job_id)

    def request_cancel(self, job_id: str) -> None:
        self.update_job(job_id, cancel_requested=True, status="CANCELLING")

    def reset_for_retry(self, job_id: str) -> None:
        self.update_job(
            job_id,
            status="QUEUED",
            cancel_requested=False,
            error_code=None,
            error_message=None,
            error_details=None,
            completed_at=None,
        )

    def upsert_cue(
        self,
        job_id: str,
        cue_index: int,
        start: float,
        duration: float,
        original_text: str,
        translated_text: str = "",
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO cues (
                    job_id, cue_index, start, duration, original_text,
                    translated_text, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, cue_index) DO UPDATE SET
                    start = excluded.start,
                    duration = excluded.duration,
                    original_text = excluded.original_text,
                    translated_text = CASE
                        WHEN excluded.translated_text <> '' THEN excluded.translated_text
                        ELSE cues.translated_text
                    END,
                    updated_at = excluded.updated_at
                """,
                (
                    job_id,
                    cue_index,
                    float(start),
                    max(0.2, float(duration)),
                    original_text,
                    translated_text,
                    utc_now(),
                ),
            )

    def set_cue_translation(self, job_id: str, cue_index: int, translated_text: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE cues SET translated_text = ?, updated_at = ?
                WHERE job_id = ? AND cue_index = ?
                """,
                (translated_text, utc_now(), job_id, cue_index),
            )

    def get_cues(self, job_id: str, after: int = -1) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT cue_index, start, duration, original_text, translated_text
                FROM cues WHERE job_id = ? AND cue_index > ? ORDER BY cue_index
                """,
                (job_id, int(after)),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_translated_cues(self, job_id: str) -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM cues WHERE job_id = ? AND translated_text <> ''",
                (job_id,),
            ).fetchone()
        return int(row["count"])

    def get_transcript_cache(self, cache_key: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM transcript_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def put_transcript_cache(
        self,
        cache_key: str,
        video_id: str,
        source_language: str,
        payload: dict[str, Any],
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO transcript_cache (
                    cache_key, video_id, source_language, pipeline_version,
                    payload, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (
                    cache_key,
                    video_id,
                    source_language,
                    PIPELINE_VERSION,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )

    def get_translation_cache(self, cache_key: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT translated_text FROM translation_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        return str(row["translated_text"]) if row else None

    def put_translation_cache(
        self,
        cache_key: str,
        source_hash: str,
        source_language: str,
        target_language: str,
        provider: str,
        model: str,
        translated_text: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO translation_cache (
                    cache_key, source_hash, source_language, target_language,
                    provider, model, translated_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    source_hash,
                    source_language,
                    target_language,
                    provider,
                    model,
                    translated_text,
                    utc_now(),
                ),
            )

    def create_dubbing_job(
        self,
        *,
        signature: str,
        source_job_id: str,
        voice: str,
        rate: float,
        voice_volume: float,
        preserve_background: bool,
        original_voice_volume: float,
        include_subtitles: bool,
        mode: str,
        provider: str,
    ) -> dict[str, Any]:
        dubbing_id = uuid.uuid4().hex
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO dubbing_jobs (
                    id, signature, source_job_id, status, stage, voice, rate,
                    voice_volume, preserve_background, original_voice_volume,
                    include_subtitles, mode, provider, created_at, updated_at
                ) VALUES (?, ?, ?, 'QUEUED', 'PREPARING', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dubbing_id, signature, source_job_id, voice, float(rate),
                    float(voice_volume), int(bool(preserve_background)),
                    float(original_voice_volume), int(bool(include_subtitles)),
                    mode, provider, now, now,
                ),
            )
        return self.get_dubbing_job(dubbing_id)

    def find_reusable_dubbing(self, signature: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM dubbing_jobs WHERE signature = ?
                  AND status IN ('QUEUED', 'RUNNING', 'COMPLETED')
                ORDER BY CASE status WHEN 'COMPLETED' THEN 0 WHEN 'RUNNING' THEN 1 ELSE 2 END,
                         updated_at DESC LIMIT 1
                """,
                (signature,),
            ).fetchone()
        return self._dubbing_from_row(row) if row else None

    def get_dubbing_job(self, dubbing_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM dubbing_jobs WHERE id = ?", (dubbing_id,)
            ).fetchone()
        return self._dubbing_from_row(row) if row else None

    def latest_dubbing_for_source(self, source_job_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM dubbing_jobs WHERE source_job_id = ? ORDER BY updated_at DESC LIMIT 1",
                (source_job_id,),
            ).fetchone()
        return self._dubbing_from_row(row) if row else None

    def update_dubbing_job(self, dubbing_id: str, **fields: Any) -> None:
        allowed = {
            "status", "stage", "progress", "completed_segments", "total_segments",
            "error_code", "error_message", "cancel_requested", "output_video_path",
            "output_subtitled_path", "output_audio_path", "started_at", "completed_at",
            "render_status", "render_progress", "render_error",
        }
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError(f"Unsupported dubbing field: {key}")
            if key == "cancel_requested" and value is not None:
                value = int(bool(value))
            assignments.append(f"{key} = ?")
            values.append(value)
        if not assignments:
            return
        assignments.append("updated_at = ?")
        values.extend([utc_now(), dubbing_id])
        with self._connect() as connection:
            connection.execute(
                f"UPDATE dubbing_jobs SET {', '.join(assignments)} WHERE id = ?", values
            )

    def request_dubbing_cancel(self, dubbing_id: str) -> None:
        self.update_dubbing_job(
            dubbing_id, cancel_requested=True, status="CANCELLING", stage="CANCELLING"
        )

    def upsert_dubbing_segment(
        self, dubbing_id: str, cue_index: int, start: float, duration: float,
        speech_text: str, voice: str, requested_rate: float, **fields: Any,
    ) -> None:
        allowed = {
            "audio_path", "audio_duration", "tempo", "scheduled_start",
            "scheduled_duration", "status", "error_message",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unsupported dubbing segment fields: {sorted(unknown)}")
        now = utc_now()
        values = {
            "audio_path": fields.get("audio_path"),
            "audio_duration": fields.get("audio_duration"),
            "tempo": fields.get("tempo", 1.0),
            "scheduled_start": fields.get("scheduled_start"),
            "scheduled_duration": fields.get("scheduled_duration"),
            "status": fields.get("status", "PENDING"),
            "error_message": fields.get("error_message"),
        }
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO dubbing_segments (
                    dubbing_id, cue_index, start, duration, speech_text, voice,
                    requested_rate, audio_path, audio_duration, tempo, scheduled_start,
                    scheduled_duration, status, error_message, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dubbing_id, cue_index) DO UPDATE SET
                    speech_text = excluded.speech_text, voice = excluded.voice,
                    requested_rate = excluded.requested_rate, audio_path = excluded.audio_path,
                    audio_duration = excluded.audio_duration, tempo = excluded.tempo,
                    scheduled_start = excluded.scheduled_start,
                    scheduled_duration = excluded.scheduled_duration, status = excluded.status,
                    error_message = excluded.error_message, updated_at = excluded.updated_at
                """,
                (
                    dubbing_id, int(cue_index), float(start), max(0.05, float(duration)),
                    speech_text, voice, float(requested_rate), values["audio_path"],
                    values["audio_duration"], float(values["tempo"]), values["scheduled_start"],
                    values["scheduled_duration"], values["status"], values["error_message"], now,
                ),
            )

    def get_dubbing_segments(self, dubbing_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM dubbing_segments WHERE dubbing_id = ? ORDER BY cue_index",
                (dubbing_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_tts_cache(self, cache_key: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tts_cache WHERE cache_key = ?", (cache_key,)
            ).fetchone()
        return dict(row) if row else None

    def put_tts_cache(
        self, cache_key: str, provider: str, voice: str, rate: float,
        speech_text: str, audio_path: str, duration: float,
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO tts_cache (
                    cache_key, provider, voice, rate, speech_text, audio_path,
                    duration, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET audio_path = excluded.audio_path,
                    duration = excluded.duration, updated_at = excluded.updated_at
                """,
                (cache_key, provider, voice, float(rate), speech_text, audio_path,
                 float(duration), now, now),
            )

    @staticmethod
    def _job_from_row(row: sqlite3.Row) -> dict[str, Any]:
        job = dict(row)
        for key in ("auto_transcribe", "is_generated", "cancel_requested"):
            job[key] = bool(job[key])
        if job.get("error_details"):
            try:
                job["error_details"] = json.loads(job["error_details"])
            except json.JSONDecodeError:
                pass
        return job

    @staticmethod
    def _dubbing_from_row(row: sqlite3.Row) -> dict[str, Any]:
        dubbing = dict(row)
        for key in ("preserve_background", "include_subtitles", "cancel_requested"):
            dubbing[key] = bool(dubbing[key])
        return dubbing
