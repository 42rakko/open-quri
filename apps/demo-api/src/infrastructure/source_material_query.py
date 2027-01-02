"""索引から、問題の根拠のブロックがある教材を引く"""

import asyncio
import sqlite3
from collections.abc import Collection
from uuid import UUID

from quri_chat_core.domain.value_objects.source_document import media_type_from_source_uri

from src.application.quiz_session import SourceMaterial


class SqliteSourceMaterialFinder:
    """SourceMaterialFinder の index.sqlite による実装"""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    async def find_visible(self, block_ids: Collection[UUID]) -> dict[UUID, SourceMaterial]:
        return await asyncio.to_thread(self._find_visible_sync, block_ids)

    def _find_visible_sync(self, block_ids: Collection[UUID]) -> dict[UUID, SourceMaterial]:
        placeholders = ",".join("?" * len(block_ids))
        rows = self._conn.execute(
            "SELECT b.id AS block_id, m.id AS material_id, m.file_name "
            "FROM blocks b JOIN materials m ON m.id = b.material_id "
            f"WHERE m.visible = 1 AND b.id IN ({placeholders})",
            [str(block_id) for block_id in block_ids],
        ).fetchall()
        return {
            UUID(row["block_id"]): SourceMaterial(
                material_id=UUID(row["material_id"]),
                media_type=media_type_from_source_uri(row["file_name"]),
            )
            for row in rows
        }
