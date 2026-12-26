"""期待するブロックの候補を探す検索のテスト"""

import sqlite3

from src.evaluation.block_search import search_block_candidates
from tests.evaluation.conftest import BLOCK_CLASS, BLOCK_CNN, BLOCK_PREP


async def _search(
    conn: sqlite3.Connection, query: str, *, lecture_slug: str | None = None, limit: int = 10
) -> list[set[str]]:
    candidates = await search_block_candidates(conn, query, lecture_slug=lecture_slug, limit=limit)
    return [{str(c.block.id), *(str(d.id) for d in c.near_duplicates)} for c in candidates]


class TestSearchBlockCandidates:
    async def test_ほぼ同じ内容のブロックを1件にまとめ見せない教材を除く(
        self, eval_index_conn: sqlite3.Connection
    ) -> None:
        found = await _search(eval_index_conn, "勾配降下法")

        assert sorted(found, key=len) == [{BLOCK_CNN}, {BLOCK_PREP, BLOCK_CLASS}]

    async def test_語が当たらなくてもほぼ同じ内容のブロックを添える(
        self, eval_index_conn: sqlite3.Connection
    ) -> None:
        assert await _search(eval_index_conn, "再掲") == [{BLOCK_PREP, BLOCK_CLASS}]

    async def test_講義で絞り込む(self, eval_index_conn: sqlite3.Connection) -> None:
        found = await _search(eval_index_conn, "勾配降下法", lecture_slug="lec-02")

        assert found == [{BLOCK_CNN}]

    async def test_見せない教材とまとめた分を除いてから件数を数える(
        self, eval_index_conn: sqlite3.Connection
    ) -> None:
        assert len(await _search(eval_index_conn, "勾配降下法", limit=2)) == 2
        assert len(await _search(eval_index_conn, "勾配降下法", limit=1)) == 1
