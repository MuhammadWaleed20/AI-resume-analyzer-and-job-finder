"""SQLite persistence layer with versioned migrations, TTL cleanup, user-scoped caching, feedback, and alerts.

Designed with ANSI-compatible SQL so migrating to PostgreSQL only requires swapping the connection driver.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from src.config import ensure_data_dir

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'created',
            progress TEXT NOT NULL DEFAULT '',
            cv_filename TEXT NOT NULL DEFAULT '',
            resume_text TEXT NOT NULL DEFAULT '',
            cv_bytes BLOB,
            profile_json TEXT NOT NULL DEFAULT '{}',
            health_json TEXT NOT NULL DEFAULT '{}',
            primary_jobs_json TEXT NOT NULL DEFAULT '[]',
            other_jobs_json TEXT NOT NULL DEFAULT '[]',
            sources_json TEXT NOT NULL DEFAULT '[]',
            token_usage_json TEXT NOT NULL DEFAULT '{}',
            cancelled INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS applications (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            title TEXT NOT NULL,
            company TEXT NOT NULL DEFAULT '',
            portal TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'saved',
            notes TEXT NOT NULL DEFAULT '',
            applied_date TEXT NOT NULL DEFAULT '',
            follow_up_date TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS llm_cache (
            cache_key TEXT PRIMARY KEY,
            model TEXT NOT NULL,
            response_text TEXT NOT NULL,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS job_cache (
            cache_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            expires_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_runs_expires ON runs (expires_at);
        CREATE INDEX IF NOT EXISTS idx_runs_user ON runs (user_id);
        CREATE INDEX IF NOT EXISTS idx_apps_user ON applications (user_id);
        CREATE INDEX IF NOT EXISTS idx_llm_cache_created ON llm_cache (created_at);
        """,
    ),
    (
        2,
        """
        ALTER TABLE llm_cache ADD COLUMN user_id TEXT NOT NULL DEFAULT '';
        CREATE INDEX IF NOT EXISTS idx_llm_cache_user ON llm_cache (user_id);

        CREATE TABLE IF NOT EXISTS match_feedback (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            label TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_feedback_user ON match_feedback (user_id);

        CREATE TABLE IF NOT EXISTS seen_jobs (
            user_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            PRIMARY KEY (user_id, job_id)
        );
        """,
    ),
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, db_path: str = "data/jobhunt.db") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            ensure_data_dir(db_path)
        self._lock = threading.RLock()
        self._apply_migrations()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _apply_migrations(self) -> None:
        with self._conn() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            existing = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
            for version, sql in MIGRATIONS:
                if version not in existing:
                    conn.executescript(sql)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, _utc_now_iso()),
                    )

    # ── Users ──
    def create_user(self, email: str, password_hash: str, display_name: str = "") -> dict[str, Any]:
        uid = f"usr_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO users (id, email, password_hash, display_name, created_at) VALUES (?, ?, ?, ?, ?)",
                (uid, email.strip().lower(), password_hash, display_name.strip(), now),
            )
        return {"id": uid, "email": email.strip().lower(), "display_name": display_name.strip()}

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
            return dict(row) if row else None

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT id, email, display_name, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def update_user_password(self, user_id: str, password_hash: str) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))

    # ── Runs & CV Retention ──
    def purge_expired(self) -> int:
        now = time.time()
        with self._conn() as conn:
            cur1 = conn.execute("DELETE FROM runs WHERE expires_at < ?", (now,))
            conn.execute("DELETE FROM job_cache WHERE expires_at < ?", (now,))
            return cur1.rowcount

    def create_run(
        self,
        user_id: str,
        cv_filename: str,
        resume_text: str,
        cv_bytes: bytes | None,
        profile: dict[str, Any],
        health: dict[str, Any],
        retention_hours: int = 24,
    ) -> str:
        self.purge_expired()
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        now = time.time()
        expires = now + max(1, retention_hours) * 3600
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    id, user_id, status, progress, cv_filename, resume_text, cv_bytes,
                    profile_json, health_json, created_at, expires_at
                ) VALUES (?, ?, 'analyzed', 'CV analyzed', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    user_id,
                    cv_filename,
                    resume_text,
                    cv_bytes,
                    json.dumps(profile, ensure_ascii=False),
                    json.dumps(health, ensure_ascii=False),
                    now,
                    expires,
                ),
            )
        return run_id

    def get_run(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        self.purge_expired()
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ? AND user_id = ?", (run_id, user_id)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["profile"] = json.loads(d.pop("profile_json") or "{}")
            d["health"] = json.loads(d.pop("health_json") or "{}")
            d["primary_jobs"] = json.loads(d.pop("primary_jobs_json") or "[]")
            d["other_jobs"] = json.loads(d.pop("other_jobs_json") or "[]")
            d["sources"] = json.loads(d.pop("sources_json") or "[]")
            d["token_usage"] = json.loads(d.pop("token_usage_json") or "{}")
            return d

    def list_runs_for_user(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        self.purge_expired()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, status, sources_json, primary_jobs_json, other_jobs_json, created_at FROM runs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "id": r["id"],
                        "status": r["status"],
                        "sources": json.loads(r["sources_json"] or "[]"),
                        "primary_jobs": json.loads(r["primary_jobs_json"] or "[]"),
                        "other_jobs": json.loads(r["other_jobs_json"] or "[]"),
                        "created_at": r["created_at"],
                    }
                )
            return out

    def update_run(self, run_id: str, user_id: str, **fields: Any) -> None:
        mapping = {
            "profile": "profile_json",
            "health": "health_json",
            "primary_jobs": "primary_jobs_json",
            "other_jobs": "other_jobs_json",
            "sources": "sources_json",
            "token_usage": "token_usage_json",
        }
        cols: list[str] = []
        vals: list[Any] = []
        for k, v in fields.items():
            if k in mapping:
                cols.append(f"{mapping[k]} = ?")
                vals.append(json.dumps(v, ensure_ascii=False))
            elif k in {"status", "progress", "cancelled"}:
                cols.append(f"{k} = ?")
                vals.append(v)
        if not cols:
            return
        vals.extend([run_id, user_id])
        with self._conn() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(cols)} WHERE id = ? AND user_id = ?", vals)

    def is_cancelled(self, run_id: str) -> bool:
        with self._conn() as conn:
            row = conn.execute("SELECT cancelled FROM runs WHERE id = ?", (run_id,)).fetchone()
            return bool(row and row["cancelled"])

    # ── Application Tracker ──
    def list_applications(self, user_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM applications WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_application(self, user_id: str, app_data: dict[str, Any]) -> dict[str, Any]:
        app_id = app_data.get("id") or f"app_{uuid.uuid4().hex[:10]}"
        now = _utc_now_iso()
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT id FROM applications WHERE user_id = ? AND (id = ? OR job_id = ?)",
                (user_id, app_id, app_data.get("job_id", "")),
            ).fetchone()
            if existing:
                app_id = existing["id"]
                conn.execute(
                    """
                    UPDATE applications
                    SET status = ?, notes = ?, applied_date = ?, follow_up_date = ?, updated_at = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (
                        app_data.get("status", "saved"),
                        app_data.get("notes", ""),
                        app_data.get("applied_date", ""),
                        app_data.get("follow_up_date", ""),
                        now,
                        app_id,
                        user_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO applications (
                        id, user_id, job_id, title, company, portal, url, status,
                        notes, applied_date, follow_up_date, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        app_id,
                        user_id,
                        app_data.get("job_id", app_id),
                        app_data.get("title", ""),
                        app_data.get("company", ""),
                        app_data.get("portal", ""),
                        app_data.get("url", ""),
                        app_data.get("status", "saved"),
                        app_data.get("notes", ""),
                        app_data.get("applied_date", ""),
                        app_data.get("follow_up_date", ""),
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
            return dict(row)

    def delete_application(self, user_id: str, app_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM applications WHERE id = ? AND user_id = ?", (app_id, user_id))
            return cur.rowcount > 0

    # ── Match Feedback (Consent-Gated) & Seen Jobs (Daily Alerts) ──
    def record_match_feedback(
        self, user_id: str, run_id: str, job_id: str, label: str, reason: str = ""
    ) -> dict[str, Any]:
        fid = f"fb_{uuid.uuid4().hex[:10]}"
        now = _utc_now_iso()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO match_feedback (id, user_id, run_id, job_id, label, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (fid, user_id, run_id, job_id, label, reason.strip(), now),
            )
        return {"id": fid, "run_id": run_id, "job_id": job_id, "label": label, "reason": reason.strip(), "created_at": now}

    def filter_unseen_jobs(self, user_id: str, job_ids: list[str], mark_seen: bool = True) -> list[str]:
        """Return only job_ids the user has not seen before; optionally record them as seen."""
        if not job_ids:
            return []
        now = _utc_now_iso()
        with self._conn() as conn:
            placeholders = ",".join("?" for _ in job_ids)
            rows = conn.execute(
                f"SELECT job_id FROM seen_jobs WHERE user_id = ? AND job_id IN ({placeholders})",
                [user_id, *job_ids],
            ).fetchall()
            already = {r["job_id"] for r in rows}
            unseen = [jid for jid in job_ids if jid not in already]
            if mark_seen and unseen:
                conn.executemany(
                    "INSERT OR IGNORE INTO seen_jobs (user_id, job_id, first_seen_at) VALUES (?, ?, ?)",
                    [(user_id, jid, now) for jid in unseen],
                )
            return unseen

    # ── Delete All User Data (including CV-derived llm_cache rows) ──
    def delete_all_user_data(self, user_id: str) -> dict[str, int]:
        with self._conn() as conn:
            r1 = conn.execute("DELETE FROM runs WHERE user_id = ?", (user_id,)).rowcount
            r2 = conn.execute("DELETE FROM applications WHERE user_id = ?", (user_id,)).rowcount
            r3 = conn.execute("DELETE FROM users WHERE id = ?", (user_id,)).rowcount
            r4 = conn.execute("DELETE FROM llm_cache WHERE user_id = ?", (user_id,)).rowcount
            r5 = conn.execute("DELETE FROM match_feedback WHERE user_id = ?", (user_id,)).rowcount
            r6 = conn.execute("DELETE FROM seen_jobs WHERE user_id = ?", (user_id,)).rowcount
            return {
                "runs_deleted": r1,
                "applications_deleted": r2,
                "users_deleted": r3,
                "llm_cache_deleted": r4,
                "feedback_deleted": r5,
                "seen_jobs_deleted": r6,
            }

    # ── Caches (LLM & Jobs) ──
    def get_llm_cache(self, cache_key: str) -> str | None:
        with self._conn() as conn:
            row = conn.execute("SELECT response_text FROM llm_cache WHERE cache_key = ?", (cache_key,)).fetchone()
            return str(row["response_text"]) if row else None

    def set_llm_cache(self, cache_key: str, model: str, response_text: str, user_id: str = "") -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO llm_cache (cache_key, model, response_text, created_at, user_id) VALUES (?, ?, ?, ?, ?)",
                (cache_key, model, response_text, time.time(), user_id),
            )

    def get_job_cache(self, cache_key: str) -> list[dict[str, Any]] | None:
        now = time.time()
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM job_cache WHERE cache_key = ? AND expires_at > ?",
                (cache_key, now),
            ).fetchone()
            return json.loads(row["payload_json"]) if row else None

    def set_job_cache(self, cache_key: str, source: str, jobs: list[dict[str, Any]], ttl_seconds: int = 1800) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO job_cache (cache_key, source, payload_json, expires_at) VALUES (?, ?, ?, ?)",
                (cache_key, source, json.dumps(jobs, ensure_ascii=False), time.time() + ttl_seconds),
            )
