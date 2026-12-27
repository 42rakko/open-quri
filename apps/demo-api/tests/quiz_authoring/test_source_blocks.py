"""問題の元にするブロックの選び方のテスト"""

import sqlite3
from pathlib import Path

import pytest

from src.quiz_authoring.source_blocks import load_source_blocks, question_id_for
from tests.quiz_authoring.conftest import AddBlock
from tests.quiz_authoring.factories import WORKBOOK, block_id, lecture_topics, long_text


def _loaded(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    return [(s.block_id.int, s.topic_slug) for s in load_source_blocks(conn, lecture_topics())]


class TestLoadSourceBlocks:
    def test_ページ範囲に入るブロックをトピックを付けて索引の順に返す(
        self, index_conn: sqlite3.Connection, add_block: AddBlock
    ) -> None:
        add_block(block_id(3), long_text("畳み込み"), page=11)
        add_block(block_id(1), long_text("勾配"), page=1)
        add_block(block_id(4), long_text("範囲外"), page=31)
        add_block(block_id(5), long_text("別の教材"), page=2, material=WORKBOOK)

        assert _loaded(index_conn) == [(1, "a"), (3, "b")]
        first = load_source_blocks(index_conn, lecture_topics())[0]
        assert (first.material_title, first.page_number) == ("講義資料", 1)
        assert first.content == long_text("勾配")

    def test_短いブロックを除く(self, index_conn: sqlite3.Connection, add_block: AddBlock) -> None:
        add_block(block_id(1), "あ" * 199, page=1)
        add_block(block_id(2), "い" * 200, page=2)
        assert _loaded(index_conn) == [(2, "a")]

    @pytest.mark.parametrize(
        "heading", ["補足 参考文献（3／3）", "宿題の提出", "次回：第5回", "今日のゴールと構成"]
    )
    def test_見出しから学ぶ内容がないと分かるブロックを除く(
        self, index_conn: sqlite3.Connection, add_block: AddBlock, heading: str
    ) -> None:
        add_block(block_id(1), f"{heading}\n{long_text('連絡')}", page=1)
        assert _loaded(index_conn) == []

    def test_本文の途中に宿題とあるだけなら除かない(
        self, index_conn: sqlite3.Connection, add_block: AddBlock
    ) -> None:
        add_block(block_id(1), f"{long_text('勾配')}宿題でも扱う。", page=1)
        assert _loaded(index_conn) == [(1, "a")]

    def test_ほぼ同じ内容のブロックは索引で先頭のものだけを残す(
        self, index_conn: sqlite3.Connection, add_block: AddBlock
    ) -> None:
        add_block(block_id(9), long_text("勾配"), page=1)
        add_block(block_id(1), long_text("勾配") + "（再掲）", page=12)
        assert _loaded(index_conn) == [(9, "a")]

    def test_受講生に見せない教材のブロックを除く(
        self, index_path: Path, index_conn: sqlite3.Connection, add_block: AddBlock
    ) -> None:
        add_block(block_id(1), long_text("勾配"), page=1)
        with sqlite3.connect(index_path) as conn:
            conn.execute("UPDATE materials SET visible = 0")
        assert _loaded(index_conn) == []


class TestQuestionIdFor:
    def test_同じブロックからは同じIDになり別のブロックでは変わる(self) -> None:
        assert question_id_for(block_id(1)) == question_id_for(block_id(1))
        assert question_id_for(block_id(1)) != question_id_for(block_id(2))

    def test_IDの決め方を変えていない(self) -> None:
        # 変わると、出題済みの問題が初見として数えられる
        assert str(question_id_for(block_id(1))) == "faad456d-deb0-5b26-b907-d11e53191152"
