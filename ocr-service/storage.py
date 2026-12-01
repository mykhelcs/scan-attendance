import csv
from datetime import datetime, timedelta, timezone
import os
import re
import sqlite3
import threading
from typing import Any

MANILA_TZ = timezone(timedelta(hours=8))
CSV_HEADER = ["Student ID", "Student Name", "Course", "Time In", "Time Out"]


def manila_now_str() -> str:
    """Return current Asia/Manila timestamp formatted as YYYY-MM-DD HH:MM:SS."""
    return datetime.now(MANILA_TZ).strftime("%Y-%m-%d %H:%M:%S")


def slugify(name: str) -> str:
    """Convert an event name into a filesystem-safe lowercase slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
    return cleaned or "event"


class AttendanceStore:
    """Thread-safe SQLite + per-event CSV persistence for multi-event attendance."""

    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        self.events_dir = os.path.join(data_dir, "events")
        self.db_path = os.path.join(data_dir, "attendance.db")
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        os.makedirs(self.events_dir, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        slug TEXT UNIQUE NOT NULL,
                        name TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 0
                    );

                    CREATE TABLE IF NOT EXISTS attendance (
                        event_id INTEGER NOT NULL,
                        student_id TEXT NOT NULL,
                        full_name TEXT NOT NULL,
                        course TEXT NOT NULL,
                        time_in TEXT NOT NULL,
                        time_out TEXT NOT NULL DEFAULT '',
                        synced INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (event_id, student_id),
                        FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
                    );
                    """
                )
                count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                if count == 0:
                    now = manila_now_str()
                    cur = conn.execute(
                        "INSERT INTO events (slug, name, created_at, is_active) VALUES (?, ?, ?, 1)",
                        ("general-attendance", "General Attendance", now),
                    )
                    conn.commit()
                    self._write_event_csv_locked(conn, cur.lastrowid)
                else:
                    active = conn.execute("SELECT id FROM events WHERE is_active = 1").fetchone()
                    if not active:
                        first = conn.execute("SELECT id FROM events ORDER BY id ASC LIMIT 1").fetchone()
                        if first:
                            conn.execute("UPDATE events SET is_active = 1 WHERE id = ?", (first["id"],))
                            conn.commit()

    def _csv_path_for_slug(self, slug: str) -> str:
        return os.path.join(self.events_dir, f"{slug}.csv")

    def _write_event_csv_locked(self, conn: sqlite3.Connection, event_id: int) -> str:
        ev = conn.execute("SELECT slug FROM events WHERE id = ?", (event_id,)).fetchone()
        if not ev:
            raise ValueError(f"Event {event_id} not found")
        rows = conn.execute(
            """
            SELECT student_id, full_name, course, time_in, time_out
            FROM attendance
            WHERE event_id = ?
            ORDER BY rowid ASC
            """,
            (event_id,),
        ).fetchall()
        csv_path = self._csv_path_for_slug(ev["slug"])
        tmp_path = f"{csv_path}.tmp"
        with open(tmp_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(CSV_HEADER)
            for row in rows:
                writer.writerow([
                    row["student_id"],
                    row["full_name"],
                    row["course"],
                    row["time_in"],
                    row["time_out"],
                ])
        os.replace(tmp_path, csv_path)
        return csv_path

    def _event_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "name": row["name"],
            "created_at": row["created_at"],
            "is_active": bool(row["is_active"]),
            "csv_filename": f"{row['slug']}.csv",
            "csv_relative_path": f"data/events/{row['slug']}.csv",
        }

    def list_events(self) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT e.*, COUNT(a.student_id) AS attendee_count
                    FROM events e
                    LEFT JOIN attendance a ON a.event_id = e.id
                    GROUP BY e.id
                    ORDER BY e.id DESC
                    """
                ).fetchall()
                result = []
                for r in rows:
                    item = self._event_dict(r)
                    item["attendee_count"] = r["attendee_count"]
                    result.append(item)
                return result

    def get_active_event(self) -> dict[str, Any]:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM events WHERE is_active = 1 LIMIT 1").fetchone()
                if not row:
                    row = conn.execute("SELECT * FROM events ORDER BY id ASC LIMIT 1").fetchone()
                if not row:
                    raise RuntimeError("No events available")
                return self._event_dict(row)

    def create_event(self, name: str, created_at: str | None = None, activate: bool = True) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Event name cannot be empty")
        base_slug = slugify(clean_name)
        ts = (created_at or manila_now_str()).strip()

        with self._lock:
            with self._connect() as conn:
                slug = base_slug
                suffix = 2
                while conn.execute("SELECT 1 FROM events WHERE slug = ?", (slug,)).fetchone():
                    slug = f"{base_slug}-{suffix}"
                    suffix += 1
                if activate:
                    conn.execute("UPDATE events SET is_active = 0")
                cur = conn.execute(
                    "INSERT INTO events (slug, name, created_at, is_active) VALUES (?, ?, ?, ?)",
                    (slug, clean_name, ts, 1 if activate else 0),
                )
                event_id = cur.lastrowid
                conn.commit()
                self._write_event_csv_locked(conn, event_id)
                row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
                item = self._event_dict(row)
                item["attendee_count"] = 0
                return item

    def activate_event(self, event_id: int) -> dict[str, Any]:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
                if not row:
                    raise ValueError(f"Event {event_id} not found")
                conn.execute("UPDATE events SET is_active = 0")
                conn.execute("UPDATE events SET is_active = 1 WHERE id = ?", (event_id,))
                conn.commit()
                self._write_event_csv_locked(conn, event_id)
                updated = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
                return self._event_dict(updated)

    def get_event_csv_path(self, event_id: int) -> str:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT slug FROM events WHERE id = ?", (event_id,)).fetchone()
                if not row:
                    raise ValueError(f"Event {event_id} not found")
                csv_path = self._csv_path_for_slug(row["slug"])
                if not os.path.exists(csv_path):
                    self._write_event_csv_locked(conn, event_id)
                return csv_path

    def checkin(
        self,
        student_id: str,
        full_name: str,
        course: str,
        timestamp: str | None = None,
        event_id: int | None = None,
    ) -> dict[str, Any]:
        sid = student_id.strip()
        if not sid:
            raise ValueError("student_id is required")
        name = full_name.strip()
        crs = course.strip()
        ts = (timestamp or manila_now_str()).strip()

        with self._lock:
            with self._connect() as conn:
                if event_id is None:
                    ev = conn.execute("SELECT * FROM events WHERE is_active = 1 LIMIT 1").fetchone()
                else:
                    ev = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
                if not ev:
                    raise ValueError("Target event not found")

                eid = ev["id"]
                existing = conn.execute(
                    """
                    SELECT student_id, full_name, course, time_in, time_out
                    FROM attendance
                    WHERE event_id = ? AND student_id = ?
                    """,
                    (eid, sid),
                ).fetchone()
                if existing:
                    return {
                        "status": "already_checked_in",
                        "event_id": eid,
                        "event_name": ev["name"],
                        "student_id": existing["student_id"],
                        "full_name": existing["full_name"],
                        "course": existing["course"],
                        "time_in": existing["time_in"],
                        "time_out": existing["time_out"],
                        "timestamp": existing["time_in"],
                    }

                conn.execute(
                    """
                    INSERT INTO attendance (event_id, student_id, full_name, course, time_in, time_out, synced)
                    VALUES (?, ?, ?, ?, ?, '', 0)
                    """,
                    (eid, sid, name, crs, ts),
                )
                conn.commit()
                self._write_event_csv_locked(conn, eid)
                return {
                    "status": "checked_in",
                    "event_id": eid,
                    "event_name": ev["name"],
                    "student_id": sid,
                    "full_name": name,
                    "course": crs,
                    "time_in": ts,
                    "time_out": "",
                    "timestamp": ts,
                }

    def list_attendance(self, event_id: int) -> dict[str, Any]:
        with self._lock:
            with self._connect() as conn:
                ev = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
                if not ev:
                    raise ValueError(f"Event {event_id} not found")
                rows = conn.execute(
                    """
                    SELECT event_id, student_id, full_name, course, time_in, time_out, synced
                    FROM attendance
                    WHERE event_id = ?
                    ORDER BY rowid DESC
                    """,
                    (event_id,),
                ).fetchall()
                records = [
                    {
                        "event_id": r["event_id"],
                        "student_id": r["student_id"],
                        "full_name": r["full_name"],
                        "course": r["course"],
                        "time_in": r["time_in"],
                        "time_out": r["time_out"],
                        "synced": bool(r["synced"]),
                    }
                    for r in rows
                ]
                timed_out_count = sum(1 for r in records if r["time_out"])
                pending_count = sum(1 for r in records if not r["synced"])
                return {
                    "event": self._event_dict(ev),
                    "summary": {
                        "total": len(records),
                        "timed_out": timed_out_count,
                        "pending_sync": pending_count,
                    },
                    "rows": records,
                }

    def search_attendance(self, event_id: int | None, query: str) -> list[dict[str, Any]]:
        q = query.strip()
        with self._lock:
            with self._connect() as conn:
                if event_id is None:
                    ev = conn.execute("SELECT id FROM events WHERE is_active = 1 LIMIT 1").fetchone()
                    if not ev:
                        return []
                    event_id = ev["id"]
                if not q:
                    rows = conn.execute(
                        """
                        SELECT event_id, student_id, full_name, course, time_in, time_out
                        FROM attendance
                        WHERE event_id = ?
                        ORDER BY (time_out = '') DESC, full_name ASC
                        LIMIT 25
                        """,
                        (event_id,),
                    ).fetchall()
                else:
                    like = f"%{q}%"
                    rows = conn.execute(
                        """
                        SELECT event_id, student_id, full_name, course, time_in, time_out
                        FROM attendance
                        WHERE event_id = ? AND (full_name LIKE ? OR student_id LIKE ?)
                        ORDER BY (time_out = '') DESC, full_name ASC
                        LIMIT 25
                        """,
                        (event_id, like, like),
                    ).fetchall()
                return [dict(r) for r in rows]

    def record_timeout(
        self,
        event_id: int | None,
        student_id: str,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        sid = student_id.strip()
        if not sid:
            raise ValueError("student_id is required")
        ts = (timestamp or manila_now_str()).strip()

        with self._lock:
            with self._connect() as conn:
                if event_id is None:
                    ev = conn.execute("SELECT * FROM events WHERE is_active = 1 LIMIT 1").fetchone()
                else:
                    ev = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
                if not ev:
                    raise ValueError("Target event not found")

                eid = ev["id"]
                row = conn.execute(
                    """
                    SELECT student_id, full_name, course, time_in, time_out
                    FROM attendance
                    WHERE event_id = ? AND student_id = ?
                    """,
                    (eid, sid),
                ).fetchone()
                if not row:
                    raise LookupError(f"Student {sid} has not checked in to {ev['name']}")

                if row["time_out"]:
                    return {
                        "status": "already_timed_out",
                        "event_id": eid,
                        "event_name": ev["name"],
                        "student_id": row["student_id"],
                        "full_name": row["full_name"],
                        "course": row["course"],
                        "time_in": row["time_in"],
                        "time_out": row["time_out"],
                    }

                conn.execute(
                    "UPDATE attendance SET time_out = ? WHERE event_id = ? AND student_id = ?",
                    (ts, eid, sid),
                )
                conn.commit()
                self._write_event_csv_locked(conn, eid)
                return {
                    "status": "timed_out",
                    "event_id": eid,
                    "event_name": ev["name"],
                    "student_id": row["student_id"],
                    "full_name": row["full_name"],
                    "course": row["course"],
                    "time_in": row["time_in"],
                    "time_out": ts,
                }

    def scan_action(
        self,
        student_id: str,
        full_name: str,
        course: str,
        mode: str = "in",
        timestamp: str | None = None,
        event_id: int | None = None,
    ) -> dict[str, Any]:
        """Dispatch a scanned ID to Time-In ('in') or Time-Out ('out') cleanly."""
        normalized_mode = (mode or "in").strip().lower()
        if normalized_mode == "in":
            return self.checkin(
                student_id=student_id,
                full_name=full_name,
                course=course,
                timestamp=timestamp,
                event_id=event_id,
            )
        if normalized_mode == "out":
            try:
                return self.record_timeout(event_id=event_id, student_id=student_id, timestamp=timestamp)
            except LookupError:
                ev = self.get_active_event() if event_id is None else self.list_attendance(event_id)["event"]
                sid = student_id.strip()
                return {
                    "status": "not_checked_in",
                    "event_id": ev["id"],
                    "event_name": ev["name"],
                    "student_id": sid,
                    "full_name": full_name.strip(),
                    "course": course.strip(),
                    "time_in": "",
                    "time_out": "",
                    "message": f"Student {sid} has not checked in yet for {ev['name']}.",
                }
        raise ValueError("mode must be 'in' or 'out'")

    def get_pending_sync(self) -> list[dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT a.event_id, e.name AS event_name, a.student_id, a.full_name, a.course, a.time_in AS timestamp
                    FROM attendance a
                    JOIN events e ON e.id = a.event_id
                    WHERE a.synced = 0
                    ORDER BY a.rowid ASC
                    """
                ).fetchall()
                return [dict(r) for r in rows]

    def mark_synced(self, items: list[dict[str, Any]]) -> int:
        pairs = []
        for item in items:
            sid = str(item.get("student_id", "")).strip()
            eid = item.get("event_id")
            if sid and eid is not None:
                pairs.append((int(eid), sid))
        if not pairs:
            return 0
        with self._lock:
            with self._connect() as conn:
                total = 0
                for eid, sid in pairs:
                    cur = conn.execute(
                        "UPDATE attendance SET synced = 1 WHERE event_id = ? AND student_id = ?",
                        (eid, sid),
                    )
                    total += cur.rowcount
                conn.commit()
                return total
