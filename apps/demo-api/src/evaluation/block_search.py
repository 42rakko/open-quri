"""期待するブロックを探すためのキーワード検索

同じ内容が予習用と当日用などの複数の教材にあるため、ほぼ同じブロックをまとめて返す。
まとまりは、質問セットの expected_block_groups の 1 組の候補になる。
"""

import sqlite3
from dataclasses import dataclass
from uuid import UUID

from src.infrastructure.retrieval.sqlite_retriever import SqliteKeywordRetriever
from src.text_similarity import are_near_duplicates, ngrams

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
    ngrams_by_id = {block.id: ngrams(block.content) for block in visible.values()}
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
            and are_near_duplicates(ngrams_by_id[hit.block_id], ngrams_by_id[block.id])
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
