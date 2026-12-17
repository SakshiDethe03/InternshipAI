import json
import random
import sqlite3
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Iterator, Mapping, Optional, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    DeltaChannelHistory,
    PendingWrite,
    SerializerProtocol,
    get_checkpoint_id,
    get_checkpoint_metadata,
)

try:
    from db.connection import get_connection, get_default_db_path
except ModuleNotFoundError:
    from app.db.connection import get_connection, get_default_db_path


class SQLiteCheckpointSaver(BaseCheckpointSaver[str]):
    """
    Persistent SQLite-backed LangGraph checkpoint saver using Python's built-in sqlite3.

    Stores checkpoints, serialized channel blobs, and pending HITL writes in SQLite so
    paused LangGraph threads (such as Human-in-the-Loop interrupt() gates) survive
    server restarts.
    """

    def __init__(
        self,
        db_path: Optional[str] = None,
        *,
        serde: Optional[SerializerProtocol] = None,
    ) -> None:
        super().__init__(serde=serde)
        self._explicit_db_path = db_path
        self._initialized_paths: set[str] = set()
        self._lock = threading.RLock()
        self._init_tables()

    @property
    def db_path(self) -> str:
        if self._explicit_db_path is not None:
            return self._explicit_db_path
        return get_default_db_path()

    def _get_conn(self) -> sqlite3.Connection:
        target = self.db_path
        conn = get_connection(target)
        if target not in self._initialized_paths:
            self._create_tables_on_conn(conn, target)
        return conn

    def _init_tables(self) -> None:
        with self._lock:
            target = self.db_path
            conn = get_connection(target)
            try:
                self._create_tables_on_conn(conn, target)
            finally:
                conn.close()

    def _create_tables_on_conn(self, conn: sqlite3.Connection, target: str) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lg_checkpoints (
                thread_id TEXT NOT NULL,
                checkpoint_ns TEXT NOT NULL DEFAULT '',
                checkpoint_id TEXT NOT NULL,
                parent_checkpoint_id TEXT,
                checkpoint_type TEXT NOT NULL,
                checkpoint_blob BLOB NOT NULL,
                metadata_type TEXT NOT NULL,
                metadata_blob BLOB NOT NULL,
                PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lg_checkpoint_blobs (
                thread_id TEXT NOT NULL,
                checkpoint_ns TEXT NOT NULL DEFAULT '',
                channel TEXT NOT NULL,
                version TEXT NOT NULL,
                blob_type TEXT NOT NULL,
                blob_data BLOB NOT NULL,
                PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lg_checkpoint_writes (
                thread_id TEXT NOT NULL,
                checkpoint_ns TEXT NOT NULL DEFAULT '',
                checkpoint_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                idx INTEGER NOT NULL,
                channel TEXT NOT NULL,
                write_type TEXT NOT NULL,
                write_blob BLOB NOT NULL,
                task_path TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
            );
            """
        )
        conn.commit()
        if target != ":memory:":
            self._initialized_paths.add(target)

    def _serialize(self, obj: Any) -> tuple[str, bytes]:
        return self.serde.dumps_typed(obj)

    def _deserialize(self, type_name: str, data: bytes) -> Any:
        return self.serde.loads_typed((type_name, bytes(data)))

    def _load_blobs(
        self,
        conn: sqlite3.Connection,
        thread_id: str,
        checkpoint_ns: str,
        versions: ChannelVersions,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for k, ver in versions.items():
            cur = conn.execute(
                """
                SELECT blob_type, blob_data FROM lg_checkpoint_blobs
                WHERE thread_id = ? AND checkpoint_ns = ? AND channel = ? AND version = ?
                """,
                (thread_id, checkpoint_ns, k, str(ver)),
            )
            row = cur.fetchone()
            if not row or row["blob_type"] == "empty":
                continue
            result[k] = self._deserialize(row["blob_type"], row["blob_data"])
        return result

    def _load_pending_writes(
        self,
        conn: sqlite3.Connection,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
    ) -> list[PendingWrite]:
        cur = conn.execute(
            """
            SELECT task_id, channel, write_type, write_blob
            FROM lg_checkpoint_writes
            WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
            ORDER BY task_id ASC, idx ASC
            """,
            (thread_id, checkpoint_ns, checkpoint_id),
        )
        return [
            (
                row["task_id"],
                row["channel"],
                self._deserialize(row["write_type"], row["write_blob"]),
            )
            for row in cur.fetchall()
        ]

    def list_thread_ids(self) -> list[str]:
        """Returns all thread IDs that have saved checkpoints in SQLite."""
        with self._lock, self._get_conn() as conn:
            cur = conn.execute("SELECT DISTINCT thread_id FROM lg_checkpoints")
            return [row["thread_id"] for row in cur.fetchall()]

    def get_delta_channel_history(
        self, *, config: RunnableConfig, channels: Sequence[str]
    ) -> Mapping[str, DeltaChannelHistory]:
        if not channels:
            return {}
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        target_id = get_checkpoint_id(config)

        with self._lock, self._get_conn() as conn:
            cur = conn.execute(
                """
                SELECT checkpoint_id, parent_checkpoint_id, checkpoint_type, checkpoint_blob
                FROM lg_checkpoints
                WHERE thread_id = ? AND checkpoint_ns = ?
                """,
                (thread_id, checkpoint_ns),
            )
            rows = {r["checkpoint_id"]: r for r in cur.fetchall()}
            if not rows:
                return {}

            current = target_id if target_id is not None else max(rows.keys())
            chain: list[str] = []
            while current is not None and current in rows:
                chain.append(current)
                current = rows[current]["parent_checkpoint_id"]

            collected_by_ch: dict[str, list[PendingWrite]] = {c: [] for c in channels}
            seed_by_ch: dict[str, Any] = {}
            remaining: set[str] = set(channels)

            for cp_id in chain:
                if not remaining:
                    break
                row = rows[cp_id]
                ckpt = self._deserialize(row["checkpoint_type"], row["checkpoint_blob"])

                terminated_here: set[str] = set()
                blob_value_by_ch: dict[str, Any] = {}
                if ckpt is not None:
                    versions = ckpt.get("channel_versions", {})
                    for ch in remaining:
                        ver = versions.get(ch)
                        if ver is None:
                            continue
                        bcur = conn.execute(
                            """
                            SELECT blob_type, blob_data FROM lg_checkpoint_blobs
                            WHERE thread_id = ? AND checkpoint_ns = ? AND channel = ? AND version = ?
                            """,
                            (thread_id, checkpoint_ns, ch, str(ver)),
                        )
                        brow = bcur.fetchone()
                        if not brow or brow["blob_type"] == "empty":
                            continue
                        blob_value_by_ch[ch] = self._deserialize(
                            brow["blob_type"], brow["blob_data"]
                        )
                        terminated_here.add(ch)

                wcur = conn.execute(
                    """
                    SELECT task_id, idx, channel, write_type, write_blob
                    FROM lg_checkpoint_writes
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    ORDER BY task_id DESC, idx DESC
                    """,
                    (thread_id, checkpoint_ns, cp_id),
                )
                for wrow in wcur.fetchall():
                    ch = wrow["channel"]
                    if ch not in remaining:
                        continue
                    collected_by_ch[ch].append(
                        (
                            wrow["task_id"],
                            ch,
                            self._deserialize(wrow["write_type"], wrow["write_blob"]),
                        )
                    )

                for ch in terminated_here:
                    seed_by_ch[ch] = blob_value_by_ch[ch]
                    remaining.discard(ch)

            result: dict[str, DeltaChannelHistory] = {}
            for ch in channels:
                entry_h: DeltaChannelHistory = {
                    "writes": list(reversed(collected_by_ch[ch]))
                }
                if ch in seed_by_ch:
                    entry_h["seed"] = seed_by_ch[ch]
                result[ch] = entry_h
            return result

    async def aget_delta_channel_history(
        self, *, config: RunnableConfig, channels: Sequence[str]
    ) -> Mapping[str, DeltaChannelHistory]:
        return self.get_delta_channel_history(config=config, channels=channels)

    def get_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        thread_id: str = config["configurable"]["thread_id"]
        checkpoint_ns: str = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)

        with self._lock, self._get_conn() as conn:
            if checkpoint_id:
                cur = conn.execute(
                    """
                    SELECT * FROM lg_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id),
                )
            else:
                cur = conn.execute(
                    """
                    SELECT * FROM lg_checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ?
                    ORDER BY checkpoint_id DESC
                    LIMIT 1
                    """,
                    (thread_id, checkpoint_ns),
                )
            row = cur.fetchone()
            if not row:
                return None

            cp_id = row["checkpoint_id"]
            parent_id = row["parent_checkpoint_id"]
            checkpoint_: Checkpoint = self._deserialize(
                row["checkpoint_type"], row["checkpoint_blob"]
            )
            metadata = self._deserialize(row["metadata_type"], row["metadata_blob"])
            channel_values = self._load_blobs(
                conn, thread_id, checkpoint_ns, checkpoint_["channel_versions"]
            )
            pending_writes = self._load_pending_writes(
                conn, thread_id, checkpoint_ns, cp_id
            )

            resolved_config: RunnableConfig = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": cp_id,
                }
            }
            parent_config: Optional[RunnableConfig] = (
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": parent_id,
                    }
                }
                if parent_id
                else None
            )

            return CheckpointTuple(
                config=resolved_config if not checkpoint_id else config,
                checkpoint={
                    **checkpoint_,
                    "channel_values": channel_values,
                },
                metadata=metadata,
                pending_writes=pending_writes,
                parent_config=parent_config,
            )

    def list(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> Iterator[CheckpointTuple]:
        conditions = []
        params: list[Any] = []

        if config:
            conditions.append("thread_id = ?")
            params.append(config["configurable"]["thread_id"])
            if "checkpoint_ns" in config["configurable"]:
                conditions.append("checkpoint_ns = ?")
                params.append(config["configurable"]["checkpoint_ns"])
            cp_id = get_checkpoint_id(config)
            if cp_id:
                conditions.append("checkpoint_id = ?")
                params.append(cp_id)

        if before:
            before_id = get_checkpoint_id(before)
            if before_id:
                conditions.append("checkpoint_id < ?")
                params.append(before_id)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT * FROM lg_checkpoints {where_clause} ORDER BY checkpoint_id DESC"

        with self._lock, self._get_conn() as conn:
            cur = conn.execute(query, tuple(params))
            rows = cur.fetchall()

            results: list[CheckpointTuple] = []
            remaining_limit = limit
            for row in rows:
                metadata = self._deserialize(row["metadata_type"], row["metadata_blob"])
                if filter and not all(
                    query_value == metadata.get(query_key)
                    for query_key, query_value in filter.items()
                ):
                    continue
                if remaining_limit is not None:
                    if remaining_limit <= 0:
                        break
                    remaining_limit -= 1

                thread_id = row["thread_id"]
                checkpoint_ns = row["checkpoint_ns"]
                cp_id = row["checkpoint_id"]
                parent_id = row["parent_checkpoint_id"]
                checkpoint_: Checkpoint = self._deserialize(
                    row["checkpoint_type"], row["checkpoint_blob"]
                )
                channel_values = self._load_blobs(
                    conn, thread_id, checkpoint_ns, checkpoint_["channel_versions"]
                )
                pending_writes = self._load_pending_writes(
                    conn, thread_id, checkpoint_ns, cp_id
                )

                results.append(
                    CheckpointTuple(
                        config={
                            "configurable": {
                                "thread_id": thread_id,
                                "checkpoint_ns": checkpoint_ns,
                                "checkpoint_id": cp_id,
                            }
                        },
                        checkpoint={
                            **checkpoint_,
                            "channel_values": channel_values,
                        },
                        metadata=metadata,
                        parent_config=(
                            {
                                "configurable": {
                                    "thread_id": thread_id,
                                    "checkpoint_ns": checkpoint_ns,
                                    "checkpoint_id": parent_id,
                                }
                            }
                            if parent_id
                            else None
                        ),
                        pending_writes=pending_writes,
                    )
                )

        for item in results:
            yield item

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        c = checkpoint.copy()
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        parent_checkpoint_id = config["configurable"].get("checkpoint_id")
        values: dict[str, Any] = c.pop("channel_values", {})  # type: ignore[misc]

        cp_type, cp_blob = self._serialize(c)
        md_type, md_blob = self._serialize(get_checkpoint_metadata(config, metadata))

        with self._lock, self._get_conn() as conn:
            for k, v in new_versions.items():
                if k in values:
                    b_type, b_data = self._serialize(values[k])
                else:
                    b_type, b_data = ("empty", b"")
                conn.execute(
                    """
                    INSERT OR REPLACE INTO lg_checkpoint_blobs (
                        thread_id, checkpoint_ns, channel, version, blob_type, blob_data
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, checkpoint_ns, k, str(v), b_type, b_data),
                )

            conn.execute(
                """
                INSERT OR REPLACE INTO lg_checkpoints (
                    thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id,
                    checkpoint_type, checkpoint_blob, metadata_type, metadata_blob
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id,
                    checkpoint_ns,
                    checkpoint["id"],
                    parent_checkpoint_id,
                    cp_type,
                    cp_blob,
                    md_type,
                    md_blob,
                ),
            )
            conn.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"]["checkpoint_id"]

        with self._lock, self._get_conn() as conn:
            for idx, (c, v) in enumerate(writes):
                mapped_idx = WRITES_IDX_MAP.get(c, idx)
                w_type, w_blob = self._serialize(v)
                if mapped_idx >= 0:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO lg_checkpoint_writes (
                            thread_id, checkpoint_ns, checkpoint_id, task_id, idx,
                            channel, write_type, write_blob, task_path
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            thread_id,
                            checkpoint_ns,
                            checkpoint_id,
                            task_id,
                            mapped_idx,
                            c,
                            w_type,
                            w_blob,
                            task_path,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO lg_checkpoint_writes (
                            thread_id, checkpoint_ns, checkpoint_id, task_id, idx,
                            channel, write_type, write_blob, task_path
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            thread_id,
                            checkpoint_ns,
                            checkpoint_id,
                            task_id,
                            mapped_idx,
                            c,
                            w_type,
                            w_blob,
                            task_path,
                        ),
                    )
            conn.commit()

    def delete_thread(self, thread_id: str) -> None:
        with self._lock, self._get_conn() as conn:
            conn.execute("DELETE FROM lg_checkpoints WHERE thread_id = ?", (thread_id,))
            conn.execute("DELETE FROM lg_checkpoint_blobs WHERE thread_id = ?", (thread_id,))
            conn.execute("DELETE FROM lg_checkpoint_writes WHERE thread_id = ?", (thread_id,))
            conn.commit()

    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        return self.get_tuple(config)

    async def alist(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> AsyncIterator[CheckpointTuple]:
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        return self.put_writes(config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        return self.delete_thread(thread_id)

    def get_next_version(self, current: Optional[str], channel: None) -> str:
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(current.split(".")[0])
        next_v = current_v + 1
        next_h = random.random()
        return f"{next_v:032}.{next_h:016}"
