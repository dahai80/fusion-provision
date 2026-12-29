"""资源台账（SQLite）：幂等键 + 实例状态记录。

注意：这里只记录**资源事实**（建了什么、什么状态、什么 IP），
不是流程编排状态机 — 断点续跑/多步骤流程归 fusion-cowork。
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Optional

from ..domain.models import IpRef, ServerRef, ServerState, ServerStatus

_SCHEMA = """
CREATE TABLE IF NOT EXISTS servers (
    client_token TEXT PRIMARY KEY,
    provider     TEXT NOT NULL,
    region       TEXT NOT NULL,
    zone         TEXT DEFAULT '',
    instance_id  TEXT NOT NULL,
    status       TEXT NOT NULL,
    public_ip    TEXT,
    allocation_id TEXT,
    private_ip   TEXT,
    message      TEXT DEFAULT '',
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_servers_instance
    ON servers(provider, instance_id);
"""


class Ledger:
    """线程安全的资源台账。client_token 唯一约束 = 幂等防线。"""

    def __init__(self, db_path: Path):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._conn.executescript(_SCHEMA)

    def try_register(self, ref: ServerRef) -> bool:
        """登记新实例。同 client_token 或同 (provider, instance_id) 已存在 → False。"""
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO servers (client_token, provider, region, zone, instance_id, status)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (ref.client_token, ref.provider, ref.region, ref.zone,
                     ref.instance_id, ServerStatus.CREATING.value),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def find_by_token(self, client_token: str) -> Optional[ServerState]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM servers WHERE client_token = ?", (client_token,)
            ).fetchone()
        return self._row_to_state(row)

    def update_state(self, client_token: str, status: ServerStatus,
                     public_ip: Optional[str] = None, allocation_id: Optional[str] = None,
                     message: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE servers SET status=?, public_ip=COALESCE(?, public_ip),"
                " allocation_id=COALESCE(?, allocation_id), message=?,"
                " updated_at=datetime('now') WHERE client_token=?",
                (status.value, public_ip, allocation_id, message, client_token),
            )
            self._conn.commit()

    def list_active(self) -> list[ServerState]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM servers WHERE status IN ('creating','running')"
            ).fetchall()
        return [self._row_to_state(r) for r in rows]

    @staticmethod
    def _row_to_state(row: Optional[sqlite3.Row]) -> Optional[ServerState]:
        if row is None:
            return None
        return ServerState(
            ref=ServerRef(
                provider=row["provider"], region=row["region"], zone=row["zone"],
                instance_id=row["instance_id"], client_token=row["client_token"],
            ),
            status=ServerStatus(row["status"]),
            public_ip=None if not row["public_ip"] else IpRef(
                ip=row["public_ip"], allocation_id=row["allocation_id"]
            ),
            private_ip=row["private_ip"],
            message=row["message"],
        )
