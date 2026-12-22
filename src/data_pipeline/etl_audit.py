"""
etl_audit.py
Writes to the existing etl_load_audit table
  (load_id, target_table, batch_label, first_date_key, last_date_key,
   rows_staged, rows_published, status ENUM('STARTED','COMPLETED','FAILED'),
   started_at, finished_at, message)

Location : <project root>/src/data_pipeline/etl_audit.py

Restart logic
  * start()   commits immediately, so a FAILED/STARTED row survives a rollback.
  * complete() runs INSIDE the caller's transaction, so the fact rows and the
               COMPLETED marker are committed together or not at all. A batch
               is therefore never "published but not marked" or the reverse.
  * fail()    is called after rollback.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

log = logging.getLogger("etl.audit")
MAX_MESSAGE = 500


def _clip(msg: Optional[str]) -> Optional[str]:
    if msg is None:
        return None
    return msg if len(msg) <= MAX_MESSAGE else msg[: MAX_MESSAGE - 3] + "..."


class Audit:
    def __init__(self, conn):
        self.conn = conn
        self.run_load_ids: List[int] = []

    # -- lifecycle ---------------------------------------------------------
    def mark_stale_started(self) -> int:
        """Any STARTED row left over from a crashed earlier run becomes FAILED.
        Safe because the pipeline lock guarantees a single running process."""
        cur = self.conn.cursor()
        cur.execute(
            "UPDATE etl_load_audit SET status='FAILED', finished_at=NOW(), "
            "message='Interrupted: run ended before completion (marked at next start)' "
            "WHERE status='STARTED'")
        n = cur.rowcount
        self.conn.commit()
        cur.close()
        if n:
            log.warning("Marked %d stale STARTED audit row(s) as FAILED.", n)
        return n

    def start(self, target: str, label: str, first_date_key: Optional[int] = None,
              last_date_key: Optional[int] = None, rows_staged: Optional[int] = None) -> int:
        """Insert a STARTED row and commit it. Call BEFORE opening the batch transaction."""
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO etl_load_audit "
            "(target_table, batch_label, first_date_key, last_date_key, rows_staged, status) "
            "VALUES (%s, %s, %s, %s, %s, 'STARTED')",
            (target, label, first_date_key, last_date_key, rows_staged))
        load_id = cur.lastrowid
        self.conn.commit()
        cur.close()
        self.run_load_ids.append(load_id)
        return load_id

    def complete(self, load_id: int, rows_published: int, note: Optional[str] = None) -> None:
        """Mark COMPLETED inside the caller's open transaction (no commit here)."""
        cur = self.conn.cursor()
        cur.execute(
            "UPDATE etl_load_audit SET status='COMPLETED', rows_published=%s, "
            "finished_at=NOW(), message=%s WHERE load_id=%s",
            (rows_published, _clip(note), load_id))
        cur.close()

    def fail(self, load_id: int, message: str) -> None:
        """Record a failure. Call after rollback; commits on its own. If the audit write
        itself fails (e.g. lost connection) the problem is logged and swallowed so that the
        ORIGINAL error is the one the caller re-raises; the stale STARTED row is repaired by
        mark_stale_started() at the next run."""
        try:
            cur = self.conn.cursor()
            cur.execute(
                "UPDATE etl_load_audit SET status='FAILED', finished_at=NOW(), message=%s "
                "WHERE load_id=%s", (_clip(message), load_id))
            self.conn.commit()
            cur.close()
        except Exception as exc:                      # noqa: BLE001 - deliberately broad
            log.error("Could not record FAILED status for load_id=%s: %s", load_id, exc)

    # -- queries -----------------------------------------------------------
    def is_completed(self, target: str, label: str) -> bool:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT 1 FROM etl_load_audit WHERE target_table=%s AND batch_label=%s "
            "AND status='COMPLETED' LIMIT 1", (target, label))
        found = cur.fetchone() is not None
        cur.close()
        return found

    def run_summary(self) -> List[Tuple]:
        if not self.run_load_ids:
            return []
        ph = ",".join(["%s"] * len(self.run_load_ids))
        cur = self.conn.cursor()
        cur.execute(
            f"SELECT load_id, target_table, batch_label, rows_staged, rows_published, "
            f"status, TIMESTAMPDIFF(SECOND, started_at, COALESCE(finished_at, NOW())) "
            f"FROM etl_load_audit WHERE load_id IN ({ph}) ORDER BY load_id",
            tuple(self.run_load_ids))
        rows = cur.fetchall()
        cur.close()
        return rows
