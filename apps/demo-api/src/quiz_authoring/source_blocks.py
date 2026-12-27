"""問題の元にする教材のブロックの選択

問題に向くかをモデルに聞いても、参考文献や宿題の案内まで「向いている」と答えたので、
文字数・見出し・内容の重複の決まりで選ぶ。
"""

import re
import sqlite3
import uuid
from dataclasses import dataclass
from uuid import UUID

from src.quiz_authoring.topics import LectureTopics
from src.text_similarity import Ngrams, are_near_duplicates, ngrams

_MIN_CHARS = 200
_HEADING_CHARS = 30
_UNSUITABLE_HEADING = re.compile(
    r"参考文献|参考資料|宿題|提出|次回|クイズ|今日のゴール|今日の流れ|うまくいかないとき"
)
_QUESTION_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "open-quri/quiz-question")


@dataclass(frozen=True)
class SourceBlock:
    block_id: UUID
    topic_slug: str
    material_title: str
    page_number: int
    content: str


def question_id_for(source_block_id: UUID) -> UUID:
    """問題の ID。1 つのブロックから 1 問だけを残すので、ブロックの ID だけで決まる"""
    return uuid.uuid5(_QUESTION_NAMESPACE, str(source_block_id))


def load_source_blocks(conn: sqlite3.Connection, topics: LectureTopics) -> list[SourceBlock]:
    """トピックのページにある、問題の元にできるブロックを索引の順に返す"""
    slugs = topics.topic_slugs_by_page()
    rows = conn.execute(
        "SELECT b.id, b.material_id, m.title, b.page_number, b.content FROM blocks b "
        "INNER JOIN materials m ON m.id = b.material_id "
        "WHERE m.visible = 1 AND m.course_slug = ? AND m.lecture_slug = ? "
        "ORDER BY m.position, m.id, b.block_number",
        (topics.course_slug, topics.lecture_slug),
    )
    blocks: list[SourceBlock] = []
    kept: list[Ngrams] = []
    for row in rows:
        slug = slugs.get((UUID(row["material_id"]), row["page_number"]))
        if slug is None or not _is_suitable(row["content"]):
            continue
        letters = ngrams(row["content"])
        if any(are_near_duplicates(letters, other) for other in kept):
            continue
        kept.append(letters)
        blocks.append(
            SourceBlock(UUID(row["id"]), slug, row["title"], row["page_number"], row["content"])
        )
    return blocks


def _is_suitable(content: str) -> bool:
    return len(content) >= _MIN_CHARS and not _UNSUITABLE_HEADING.search(content[:_HEADING_CHARS])
