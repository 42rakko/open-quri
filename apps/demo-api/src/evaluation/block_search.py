"""期待するブロックを探すためのキーワード検索

同じ内容が予習用と当日用などの複数の教材にあるため、ほぼ同じブロックをまとめて返す。
まとまりは、質問セットの expected_block_groups の 1 組の候補になる。
"""

import re
import sqlite3
from dataclasses import dataclass
from uuid import UUID

from src.infrastructure.retrieval.sqlite_retriever import SqliteKeywordRetriever

_NGRAM_CHARS = 5
_NEAR_DUPLICATE_SIMILARITY = 0.8
# SQLite の LIMIT は負の数で無制限になる
_NO_LIMIT = -1


@dataclass(frozen=True)
class Block:
    """受講生に見せる教材のブロック"""

    id: UUID
    title: str
    lecture_slug: str
    page_number: int | None
    content: str


@dataclass(frozen=True)
class BlockCandidate:
    """期待するブロックの候補と、内容がほぼ同じほかのブロック"""

    block: Block
    near_duplicates: tuple[Block, ...]


async def search_block_candidates(
    conn: sqlite3.Connection, query: str, *, lecture_slug: str | None, limit: int
) -> list[BlockCandidate]:
    """キーワードに合うブロックを、当たった語の多い順に limit 件まで返す

    受講生に見せない教材は引用されず、期待するブロックにできないので除く。
    """
    visible = _load_visible_blocks(conn, lecture_slug)
    ngrams = {block.id: _ngrams(block.content) for block in visible.values()}
    hits = await SqliteKeywordRetriever(conn, top_k=_NO_LIMIT).search(
        query, lecture_slug=lecture_slug
    )

    candidates: list[BlockCandidate] = []
    listed: set[UUID] = set()
    for hit in hits:
        if len(candidates) == limit:
            break
        if hit.block_id not in visible or hit.block_id in listed:
            continue
        # 語が当たらなかったブロックにも同じ内容のものがあるので、当たった分だけでなく全体から探す
        near_duplicates = tuple(
            block
            for block in visible.values()
            if block.id != hit.block_id
            and _similarity(ngrams[hit.block_id], ngrams[block.id]) >= _NEAR_DUPLICATE_SIMILARITY
        )
        listed.update(block.id for block in near_duplicates)
        candidates.append(BlockCandidate(visible[hit.block_id], near_duplicates))
    return candidates


def _load_visible_blocks(conn: sqlite3.Connection, lecture_slug: str | None) -> dict[UUID, Block]:
    rows = conn.execute(
        "SELECT b.id, m.title, m.lecture_slug, b.page_number, b.content FROM blocks b "
        "INNER JOIN materials m ON m.id = b.material_id "
        "WHERE m.visible = 1 AND (? IS NULL OR m.lecture_slug = ?) "
        "ORDER BY m.lecture_slug, m.position, b.block_number",
        (lecture_slug, lecture_slug),
    )
    blocks = (Block(UUID(row["id"]), *tuple(row)[1:]) for row in rows)
    return {block.id: block for block in blocks}


def _ngrams(text: str) -> frozenset[str]:
    """空白と記号の違いを除いて、連続する 5 文字の集まりにする"""
    letters = re.sub(r"\W+", "", text)
    last_start = max(len(letters) - _NGRAM_CHARS, 0)
    return frozenset(letters[i : i + _NGRAM_CHARS] for i in range(last_start + 1))


def _similarity(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b)
