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

from app.migrations import SCHEMA_VERSION, backup_before_migration, migrate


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
                existing_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if existing_version > SCHEMA_VERSION:
                    raise RuntimeError("Database schema is newer than this application.")
                if existing_version < SCHEMA_VERSION:
                    backup_before_migration(self.database_path)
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
                        quality_profile TEXT NOT NULL DEFAULT 'balanced',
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
                migrate(connection, self.database_path, backed_up=True)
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
        quality_profile: str = "balanced",
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO jobs (
                    id, signature, pipeline_version, video_id, video_url, source_platform,
                    source_language_requested, target_language, provider_requested,
                    auto_transcribe, quality_profile, status, step, progress, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', 'VALIDATING_SOURCE', 0, ?, ?)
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
                    quality_profile,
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
                        WHEN cues.manual_translation = 1 THEN cues.translated_text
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

    def set_cue_translation(self, job_id: str, cue_index: int, translated_text: str, *, manual: bool | None = None, unit_id: str | None = None, metadata: dict[str, Any] | None = None, force: bool = False) -> None:
        with self._connect() as connection:
            assignments = ["translated_text = ?", "updated_at = ?"]
            values: list[Any] = [translated_text, utc_now()]
            if manual is not None:
                assignments.append("manual_translation = ?")
                values.append(int(bool(manual)))
            if unit_id is not None:
                assignments.append("translation_unit_id = ?")
                values.append(unit_id)
            if metadata is not None:
                assignments.append("translation_metadata = ?")
                values.append(json.dumps(metadata, ensure_ascii=False))
            where = "WHERE job_id = ? AND cue_index = ?"
            if not force:
                where += " AND manual_translation = 0"
            values.extend([job_id, cue_index])
            connection.execute(
                f"UPDATE cues SET {', '.join(assignments)} {where}", values,
            )
            if manual is not None:
                connection.execute("UPDATE jobs SET export_status='NOT_STARTED',export_progress=0 WHERE id=?", (job_id,))

    def update_cue_translation(self, job_id: str, cue_index: int, translated_text: str, *, locked: bool = True) -> None:
        self.set_cue_translation(job_id, cue_index, translated_text, manual=locked, force=True)

    def fill_unit_translations(self, job_id: str, unit_id: str, parts: list[tuple[int, str]], metadata: dict[str, Any]) -> int:
        """Commit one unit atomically; edits made during a request win."""
        changed = 0
        with self._connect() as connection:
            for cue_index, text in parts:
                if not text.strip():
                    continue
                result = connection.execute(
                    """UPDATE cues SET translated_text=?, translation_unit_id=?, translation_metadata=?, updated_at=?
                       WHERE job_id=? AND cue_index=? AND manual_translation=0 AND translated_text=''""",
                    (text, unit_id, json.dumps(metadata, ensure_ascii=False), utc_now(), job_id, cue_index),
                )
                changed += result.rowcount
        return changed

    def clear_cue_translation_lock(self, job_id: str, cue_index: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE cues SET manual_translation=0, updated_at=? WHERE job_id=? AND cue_index=?", (utc_now(), job_id, cue_index))

    def get_cues(self, job_id: str, after: int = -1, through: int = 9223372036854775807) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT cue_index, start, duration, original_text, translated_text,
                       speaker_id, qa_status, qa_warnings, words_json,
                       manual_translation, translation_unit_id, translation_metadata
                FROM cues WHERE job_id = ? AND cue_index > ? AND cue_index <= ? ORDER BY cue_index
                """,
                (job_id, int(after), int(through)),
            ).fetchall()
        return [
            {
                **dict(row),
                "qa_warnings": json.loads(row["qa_warnings"] or "[]"),
                "words": json.loads(row["words_json"]) if row["words_json"] else None,
                "manual_translation": bool(row["manual_translation"]),
                "translation_metadata": json.loads(row["translation_metadata"] or "{}"),
            }
            for row in rows
        ]

    def set_cue_qa(self, job_id: str, cue_index: int, status: str, warnings: list[str]) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE cues SET qa_status=?, qa_warnings=?, updated_at=? WHERE job_id=? AND cue_index=?",
                (status, json.dumps(warnings), utc_now(), job_id, cue_index),
            )

    def set_cue_speaker(self, job_id: str, cue_index: int, speaker_id: str | None) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE cues SET speaker_id=?, updated_at=? WHERE job_id=? AND cue_index=?",
                (speaker_id, utc_now(), job_id, cue_index),
            )

    def set_cue_words(self, job_id: str, cue_index: int, words: list[dict[str, Any]]) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE cues SET words_json=?, updated_at=? WHERE job_id=? AND cue_index=?",
                (json.dumps(words, ensure_ascii=False), utc_now(), job_id, cue_index),
            )

    def update_cue_timing(self, job_id: str, cue_index: int, start: float, duration: float) -> None:
        if start < 0 or duration <= 0:
            raise ValueError("Thời gian bắt đầu và thời lượng phải lớn hơn 0.")
        with self._connect() as connection:
            connection.execute(
                "UPDATE cues SET start=?, duration=?, updated_at=? WHERE job_id=? AND cue_index=?",
                (float(start), float(duration), utc_now(), job_id, int(cue_index)),
            )
            connection.execute("UPDATE jobs SET export_status='NOT_STARTED',export_progress=0 WHERE id=?", (job_id,))

    def split_cue(
        self,
        job_id: str,
        cue_index: int,
        split_time: float,
        first_original: str,
        second_original: str,
        first_translated: str = "",
        second_translated: str = "",
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM cues WHERE job_id=? AND cue_index=?",
                (job_id, cue_index),
            ).fetchone()
            if not row:
                raise KeyError("Không tìm thấy dòng phụ đề.")

            orig_start = float(row["start"])
            orig_duration = float(row["duration"])
            orig_end = orig_start + orig_duration

            if not (orig_start + 0.2 <= split_time <= orig_end - 0.2):
                raise ValueError("Thời điểm tách phải nằm giữa thời gian bắt đầu và kết thúc của câu.")

            if not first_original.strip() or not second_original.strip():
                orig_words = row["original_text"].split()
                mid = max(1, len(orig_words) // 2)
                first_original = " ".join(orig_words[:mid])
                second_original = " ".join(orig_words[mid:]) or first_original

            if not first_translated.strip() and not second_translated.strip() and row["translated_text"]:
                trans_words = row["translated_text"].split()
                mid = max(1, len(trans_words) // 2)
                first_translated = " ".join(trans_words[:mid])
                second_translated = " ".join(trans_words[mid:]) or first_translated

            first_dur = round(split_time - orig_start, 3)
            second_dur = round(orig_end - split_time, 3)
            now = utc_now()

            # Shift subsequent cues by +1 safely via negative temporary IDs
            connection.execute(
                "UPDATE cues SET cue_index = -cue_index WHERE job_id = ? AND cue_index > ?",
                (job_id, cue_index),
            )
            connection.execute(
                "UPDATE cues SET cue_index = (-cue_index) + 1 WHERE job_id = ? AND cue_index < 0",
                (job_id,),
            )

            # Update first half
            connection.execute(
                """UPDATE cues SET duration=?, original_text=?, translated_text=?, manual_translation=1, words_json=NULL, translation_unit_id=NULL, translation_metadata='{}', updated_at=?
                   WHERE job_id=? AND cue_index=?""",
                (first_dur, first_original.strip(), first_translated.strip(), now, job_id, cue_index),
            )
            # Insert second half
            connection.execute(
                """INSERT INTO cues(job_id, cue_index, start, duration, original_text, translated_text, speaker_id, manual_translation, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                (job_id, cue_index + 1, split_time, second_dur, second_original.strip(), second_translated.strip(), row["speaker_id"], now),
            )
            connection.execute(
                "UPDATE jobs SET total_segments = total_segments + 1, export_status='NOT_STARTED',export_progress=0, updated_at=? WHERE id=?",
                (now, job_id),
            )
        return self.get_cues(job_id)

    def merge_cues(self, job_id: str, cue_index: int) -> list[dict[str, Any]]:
        with self._connect() as connection:
            c1 = connection.execute("SELECT * FROM cues WHERE job_id=? AND cue_index=?", (job_id, cue_index)).fetchone()
            c2 = connection.execute("SELECT * FROM cues WHERE job_id=? AND cue_index=?", (job_id, cue_index + 1)).fetchone()
            if not c1 or not c2:
                raise KeyError("Cần 2 câu phụ đề liền kề để gộp.")

            combined_start = float(c1["start"])
            combined_end = max(float(c1["start"]) + float(c1["duration"]), float(c2["start"]) + float(c2["duration"]))
            combined_duration = round(combined_end - combined_start, 3)

            combined_orig = f"{c1['original_text']} {c2['original_text']}".strip()
            combined_trans = f"{c1['translated_text']} {c2['translated_text']}".strip()
            now = utc_now()

            # Update cue1
            connection.execute(
                """UPDATE cues SET duration=?, original_text=?, translated_text=?, manual_translation=1, words_json=NULL, translation_unit_id=NULL, translation_metadata='{}', updated_at=?
                   WHERE job_id=? AND cue_index=?""",
                (combined_duration, combined_orig, combined_trans, now, job_id, cue_index),
            )
            # Delete cue2
            connection.execute("DELETE FROM cues WHERE job_id=? AND cue_index=?", (job_id, cue_index + 1))

            # Shift subsequent cues down by 1 safely via negative temporary IDs
            connection.execute(
                "UPDATE cues SET cue_index = -cue_index WHERE job_id = ? AND cue_index > ?",
                (job_id, cue_index + 1),
            )
            connection.execute(
                "UPDATE cues SET cue_index = (-cue_index) - 1 WHERE job_id = ? AND cue_index < 0",
                (job_id,),
            )
            connection.execute(
                "UPDATE jobs SET total_segments = MAX(1, total_segments - 1), export_status='NOT_STARTED',export_progress=0, updated_at=? WHERE id=?",
                (now, job_id),
            )
        return self.get_cues(job_id)

    def get_bookmarks(self, job_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM bookmarks WHERE job_id = ? ORDER BY timestamp ASC",
                (job_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_bookmark(self, job_id: str, timestamp: float, label: str, note: str = "") -> dict[str, Any]:
        bm_id = str(uuid.uuid4())[:8]
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO bookmarks(id, job_id, timestamp, label, note, created_at) VALUES(?, ?, ?, ?, ?, ?)",
                (bm_id, job_id, float(timestamp), label.strip(), note.strip(), now),
            )
        return {"id": bm_id, "job_id": job_id, "timestamp": float(timestamp), "label": label.strip(), "note": note.strip(), "created_at": now}

    def delete_bookmark(self, bookmark_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
            return cursor.rowcount > 0

    def get_saved_phrases(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM saved_phrases ORDER BY created_at DESC",
            ).fetchall()
        return [dict(row) for row in rows]

    def add_saved_phrase(self, source_text: str, translated_text: str, job_id: str | None = None, timestamp: float | None = None, note: str = "") -> dict[str, Any]:
        phrase_id = str(uuid.uuid4())[:8]
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO saved_phrases(id, job_id, source_text, translated_text, timestamp, note, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (phrase_id, job_id, source_text.strip(), translated_text.strip(), float(timestamp) if timestamp is not None else None, note.strip(), now),
            )
        return {
            "id": phrase_id,
            "job_id": job_id,
            "source_text": source_text.strip(),
            "translated_text": translated_text.strip(),
            "timestamp": float(timestamp) if timestamp is not None else None,
            "note": note.strip(),
            "created_at": now,
        }

    def delete_saved_phrase(self, phrase_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM saved_phrases WHERE id = ?", (phrase_id,))
            return cursor.rowcount > 0

    def upsert_speaker(self, job_id: str, speaker_id: str, label: str, voice: str | None = None) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO speakers(job_id,speaker_id,label,voice,created_at,updated_at)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(job_id,speaker_id) DO UPDATE SET
                   label=excluded.label, voice=excluded.voice, updated_at=excluded.updated_at""",
                (job_id, speaker_id, label, voice, now, now),
            )

    def list_speakers(self, job_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT speaker_id,label,voice FROM speakers WHERE job_id=? ORDER BY speaker_id",
                (job_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_glossary_term(
        self, source_language: str, target_language: str,
        source_term: str, preferred_translation: str,
        *, do_not_translate: bool = False, case_sensitive: bool = False,
    ) -> dict[str, Any]:
        glossary_id = stable_hash(source_language, target_language)
        term_id = uuid.uuid4().hex
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO glossary(id,name,source_language,target_language,created_at,updated_at)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                   version=glossary.version+1, updated_at=excluded.updated_at""",
                (glossary_id, f"{source_language} -> {target_language}",
                 source_language, target_language, now, now),
            )
            connection.execute(
                """INSERT INTO glossary_terms
                   (id,glossary_id,source_term,preferred_translation,do_not_translate,case_sensitive,updated_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (term_id, glossary_id, source_term, preferred_translation,
                 int(do_not_translate), int(case_sensitive), now),
            )
        return {"id": term_id, "source_term": source_term,
                "preferred_translation": preferred_translation,
                "do_not_translate": do_not_translate, "case_sensitive": case_sensitive}

    def list_glossary_terms(self, source_language: str, target_language: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT t.id,t.source_term,t.preferred_translation,t.do_not_translate,t.case_sensitive
                   FROM glossary_terms t JOIN glossary g ON g.id=t.glossary_id
                   WHERE g.source_language=? AND g.target_language=?
                   ORDER BY length(t.source_term) DESC,t.id""",
                (source_language, target_language),
            ).fetchall()
        return [{**dict(row), "do_not_translate": bool(row["do_not_translate"]),
                 "case_sensitive": bool(row["case_sensitive"])} for row in rows]

    def delete_glossary_term(self, term_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT glossary_id FROM glossary_terms WHERE id=?", (term_id,)
            ).fetchone()
            if not row:
                return False
            connection.execute("DELETE FROM glossary_terms WHERE id=?", (term_id,))
            connection.execute(
                "UPDATE glossary SET version=version+1,updated_at=? WHERE id=?",
                (utc_now(), row["glossary_id"]),
            )
        return True

    def glossary_hash(self, source_language: str, target_language: str) -> str:
        terms = self.list_glossary_terms(source_language, target_language)
        return stable_hash(terms) if terms else ""

    def get_translation_memory(self, cache_key: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT translated_text FROM translation_memory WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
        return str(row["translated_text"]) if row else None

    def put_translation_memory(
        self, cache_key: str, source_language: str, target_language: str,
        provider: str, model: str, glossary_hash: str,
        normalized_text: str, translated_text: str,
    ) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO translation_memory
                   (cache_key,source_language,target_language,provider,model,glossary_hash,
                    normalized_text,translated_text,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(cache_key) DO UPDATE SET
                   translated_text=excluded.translated_text,updated_at=excluded.updated_at""",
                (cache_key, source_language, target_language, provider, model,
                 glossary_hash, normalized_text, translated_text, now, now),
            )

    def count_translated_cues(self, job_id: str) -> int:
        with self._connect() as connection:
            return sum(bool(row[0].strip()) for row in connection.execute(
                "SELECT translated_text FROM cues WHERE job_id = ?", (job_id,)))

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

    def get_translation_unit_cache(self, cache_key: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute("SELECT translated_text FROM translation_unit_cache WHERE cache_key=?", (cache_key,)).fetchone()
        return str(row["translated_text"]) if row else None

    def get_translation_unit_cache_entry(self, cache_key: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute("SELECT translated_text,provider,model FROM translation_unit_cache WHERE cache_key=?", (cache_key,)).fetchone()
        return dict(row) if row else None

    def put_translation_unit_cache(self, cache_key: str, *, source_language: str, target_language: str, provider: str, model: str, glossary_hash: str, strategy_version: str, context_hash: str, source_text: str, translated_text: str) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute("""INSERT INTO translation_unit_cache(cache_key,source_language,target_language,provider,model,glossary_hash,strategy_version,context_hash,source_text,translated_text,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET translated_text=excluded.translated_text,updated_at=excluded.updated_at""", (cache_key, source_language, target_language, provider, model, glossary_hash, strategy_version, context_hash, source_text, translated_text, now, now))

    def put_job_metrics(self, job_id: str, metrics: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute("""INSERT INTO job_metrics(job_id,metrics_json,updated_at) VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET metrics_json=excluded.metrics_json,updated_at=excluded.updated_at""", (job_id, json.dumps(metrics, ensure_ascii=False), utc_now()))

    def get_job_metrics(self, job_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute("SELECT metrics_json FROM job_metrics WHERE job_id=?", (job_id,)).fetchone()
        return json.loads(row["metrics_json"] or "{}") if row else {}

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
