"""評価のテスト用の索引。表示する教材 2 つと、受講生に見せない文字起こしを持つ"""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.infrastructure.index_db import EmbeddingModel, connect_index, create_index_schema

SOURCE_SHA256 = "a" * 64
BLOCK_PREP = "00000000-0000-4000-8000-000000000001"
BLOCK_CLASS = "00000000-0000-4000-8000-000000000002"
BLOCK_CNN = "00000000-0000-4000-8000-000000000003"
BLOCK_HIDDEN = "00000000-0000-4000-8000-000000000004"
_TEXT = "勾配降下法は、損失関数の値が小さくなる向きに、重みを少しずつ更新していく手法である。"


@pytest.fixture
def eval_index_path(tmp_path: Path) -> Path:
    path = tmp_path / "eval-index.sqlite"
    conn = sqlite3.connect(path)
    create_index_schema(conn, embedding_model=EmbeddingModel(name="fake", dimensions=4))
    conn.execute(
        "INSERT INTO index_meta (key, value) VALUES ('source_index_sha256', ?)", (SOURCE_SHA256,)
    )
    conn.execute("INSERT INTO courses (slug, title) VALUES ('ai', 'AI')")
    conn.executemany(
        "INSERT INTO lectures (course_slug, slug, title) VALUES ('ai', ?, ?)",
        [("lec-01", "第1回"), ("lec-02", "第2回")],
    )
    materials = [
        ("10000000-0000-4000-8000-000000000001", "lec-01", "第1回 予習用", 1),
        ("10000000-0000-4000-8000-000000000002", "lec-01", "第1回 講義資料", 1),
        ("10000000-0000-4000-8000-000000000003", "lec-02", "第2回 講義資料", 1),
        ("10000000-0000-4000-8000-000000000004", "lec-01", "第1回 文字起こし", 0),
    ]
    conn.executemany(
        "INSERT INTO materials (id, course_slug, lecture_slug, title, file_name, visible) "
        "VALUES (?, 'ai', ?, ?, 'file.pdf', ?)",
        materials,
    )
    contents = [
        (BLOCK_PREP, _TEXT),
        (BLOCK_CLASS, _TEXT.replace("、", " ") + "（再掲）"),
        (BLOCK_CNN, "畳み込み層は、勾配降下法で学習したフィルタを使って、画像の特徴を取り出す。"),
        (BLOCK_HIDDEN, _TEXT),
    ]
    conn.executemany(
        "INSERT INTO blocks (id, material_id, block_number, content, page_number) "
        "VALUES (?, ?, 1, ?, 7)",
        [
            (block, material[0], text)
            for (block, text), material in zip(contents, materials, strict=True)
        ],
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def eval_index_conn(eval_index_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect_index(eval_index_path)
    yield conn
    conn.close()
