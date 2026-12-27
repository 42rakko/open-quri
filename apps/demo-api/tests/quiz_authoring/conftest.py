"""問題づくりのテスト用の索引"""

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from src.infrastructure.index_db import EmbeddingModel, connect_index, create_index_schema
from tests.quiz_authoring.factories import SLIDES, WORKBOOK

AddBlock = Callable[..., None]


@pytest.fixture
def index_path(tmp_path: Path) -> Path:
    path = tmp_path / "index.sqlite"
    conn = sqlite3.connect(path)
    create_index_schema(conn, embedding_model=EmbeddingModel(name="fake", dimensions=4))
    conn.execute("INSERT INTO courses (slug, title) VALUES ('ai', 'AI')")
    conn.execute("INSERT INTO lectures (course_slug, slug, title) VALUES ('ai', 'lec-01', '第1回')")
    conn.executemany(
        "INSERT INTO materials (id, course_slug, lecture_slug, title, file_name, visible, position)"
        " VALUES (?, 'ai', 'lec-01', ?, 'file.pdf', ?, ?)",
        [
            (str(SLIDES), "講義資料", 1, 0),
            (str(WORKBOOK), "演習資料", 1, 1),
        ],
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def add_block(index_path: Path) -> AddBlock:
    """索引にブロックを足す。ページ番号とブロック番号は同じにする"""

    def add(block_id: object, content: str, *, page: int, material: object = SLIDES) -> None:
        with sqlite3.connect(index_path) as conn:
            conn.execute(
                "INSERT INTO blocks (id, material_id, block_number, content, page_number) "
                "VALUES (?, ?, ?, ?, ?)",
                (str(block_id), str(material), page, content, page),
            )

    return add


@pytest.fixture
def index_conn(index_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect_index(index_path)
    yield conn
    conn.close()
