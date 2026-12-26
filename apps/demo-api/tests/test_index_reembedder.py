"""教材索引の再埋め込み（index_reembedder.py）の単体テスト"""

import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from src.infrastructure.index_db import (
    SCHEMA_VERSION,
    EmbeddingModel,
    IndexNotFoundError,
    connect_index,
    create_index_schema,
    ensure_index_embedding_model,
    get_index_meta,
)
from src.infrastructure.index_reembedder import (
    ReembedError,
    ReembedVerificationError,
    reembed_index,
    verify_reembedded_index,
)
from src.infrastructure.retrieval.sqlite_retriever import _blob_to_embedding, _embedding_to_blob

_SOURCE_MODEL = EmbeddingModel(name="text-embedding-3-small", dimensions=4)
_TARGET_MODEL = EmbeddingModel(name="amazon.titan-embed-text-v2:0", dimensions=1024)


class _FakeEmbedder:
    """決定論的な埋め込みを返す偽の Embedder"""

    def __init__(
        self,
        model: EmbeddingModel = _TARGET_MODEL,
        *,
        fail_on_call: int | None = None,
        override_dimensions: int | None = None,
    ) -> None:
        self.model = model
        self._fail_on_call = fail_on_call
        self._override_dimensions = override_dimensions
        self._calls = 0

    async def embed(self, text: str) -> list[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        self._calls += 1
        if self._fail_on_call is not None and self._calls >= self._fail_on_call:
            raise RuntimeError("埋め込み API の呼び出しに失敗しました")
        dims = self._override_dimensions or self.model.dimensions
        return [[float((i + 1) % 7) / 10.0] * dims for i, _ in enumerate(texts)]


def _create_source_index(path: Path, *, extra_block_content: str | None = None) -> Path:
    """テスト用の配布原本 index.sqlite を作る"""
    conn = sqlite3.connect(path)
    try:
        create_index_schema(conn, embedding_model=_SOURCE_MODEL)
        conn.execute("INSERT INTO courses (slug, title, position) VALUES ('ai', 'AI 基礎', 0)")
        conn.execute(
            "INSERT INTO lectures (course_slug, slug, title, position) "
            "VALUES ('ai', 'lec01', '第 1 回', 0)"
        )
        conn.execute(
            "INSERT INTO materials (id, course_slug, lecture_slug, title, file_name, visible, position) "
            "VALUES ('mat-1', 'ai', 'lec01', '講義資料 1', 'lec01.pdf', 1, 0)"
        )
        blocks = [
            ("blk-1", "mat-1", 1, "深層学習の基礎について説明する。", 1),
            ("blk-2", "mat-1", 2, "勾配降下法は損失関数を最小化する手法である。", 2),
        ]
        if extra_block_content is not None:
            blocks.append(("blk-3", "mat-1", 3, extra_block_content, 3))
        conn.executemany(
            "INSERT INTO blocks (id, material_id, block_number, content, page_number) "
            "VALUES (?, ?, ?, ?, ?)",
            blocks,
        )
        chunks = [
            (
                "blk-1",
                0,
                "深層学習の基礎について説明する。",
                _embedding_to_blob([0.1, 0.2, 0.3, 0.4]),
            ),
            (
                "blk-2",
                0,
                "勾配降下法は損失関数を最小化する手法である。",
                _embedding_to_blob([0.5, 0.6, 0.7, 0.8]),
            ),
        ]
        if extra_block_content is not None:
            chunks.append(
                ("blk-3", 0, extra_block_content, _embedding_to_blob([0.9, 0.8, 0.7, 0.6]))
            )
        conn.executemany(
            "INSERT INTO chunks (block_id, chunk_idx, chunk_text, embedding) VALUES (?, ?, ?, ?)",
            chunks,
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestReembedIndex:
    async def test_ブロックとチャンクの本文とIDとschema_versionとインデックスが変わらず埋め込みとindex_metaだけが替わる(
        self, tmp_path: Path
    ) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        embedder = _FakeEmbedder(_TARGET_MODEL)

        summary = await reembed_index(source, output, embedder)

        assert summary.blocks == 2
        assert summary.chunks == 2
        assert summary.embedding_model == _TARGET_MODEL
        assert summary.source_index_sha256 == _sha256(source)

        src_conn = connect_index(source)
        out_conn = connect_index(output)
        try:
            # demo-api 起動時の埋め込みモデル照合を通る
            ensure_index_embedding_model(out_conn, _TARGET_MODEL)
            assert get_index_meta(out_conn, "schema_version") == SCHEMA_VERSION
            assert get_index_meta(out_conn, "embedding_model") == _TARGET_MODEL.name
            assert get_index_meta(out_conn, "embedding_dimensions") == str(_TARGET_MODEL.dimensions)
            assert get_index_meta(out_conn, "source_index_sha256") == _sha256(source)

            # ブロック・チャンクの ID と本文が変わらない
            assert (
                out_conn.execute(
                    "SELECT id, material_id, block_number, content, page_number FROM blocks ORDER BY id"
                ).fetchall()
                == src_conn.execute(
                    "SELECT id, material_id, block_number, content, page_number FROM blocks ORDER BY id"
                ).fetchall()
            )
            assert (
                out_conn.execute(
                    "SELECT id, block_id, chunk_idx, chunk_text FROM chunks ORDER BY id"
                ).fetchall()
                == src_conn.execute(
                    "SELECT id, block_id, chunk_idx, chunk_text FROM chunks ORDER BY id"
                ).fetchall()
            )

            # すべての埋め込みが Titan の次元数（1024）になっている
            blobs = [
                row[0]
                for row in out_conn.execute("SELECT embedding FROM chunks ORDER BY id").fetchall()
            ]
            assert len(blobs) == 2
            assert all(len(_blob_to_embedding(b)) == _TARGET_MODEL.dimensions for b in blobs)

            # インデックス 2 つが保たれている
            indexes = {
                row[0]
                for row in out_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                ).fetchall()
            }
            assert {"blocks_material_id_idx", "chunks_block_id_idx"}.issubset(indexes)
        finally:
            src_conn.close()
            out_conn.close()

    async def test_原本が替わって再実行するとsource_index_sha256も替わる(
        self, tmp_path: Path
    ) -> None:
        source_v1 = _create_source_index(tmp_path / "index.v1.sqlite")
        source_v2 = _create_source_index(
            tmp_path / "index.v2.sqlite", extra_block_content="第 10 回の追加教材である。"
        )
        output = tmp_path / "index.sqlite"
        embedder = _FakeEmbedder(_TARGET_MODEL)

        summary_v1 = await reembed_index(source_v1, output, embedder)
        summary_v2 = await reembed_index(source_v2, output, embedder)

        assert summary_v1.source_index_sha256 == _sha256(source_v1)
        assert summary_v2.source_index_sha256 == _sha256(source_v2)
        assert summary_v1.source_index_sha256 != summary_v2.source_index_sha256
        assert summary_v2.chunks == 3

        conn = connect_index(output)
        try:
            assert get_index_meta(conn, "source_index_sha256") == _sha256(source_v2)
        finally:
            conn.close()

    async def test_複製した中身のハッシュ値を記録する(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        newer = _create_source_index(
            tmp_path / "newer.sqlite", extra_block_content="第 10 回の追加教材である。"
        )
        real_copyfile = shutil.copyfile

        def copy_after_source_replaced(src: Path, dst: Path) -> Path:
            # ハッシュ値の計算と複製の間に、配布原本が新しい版に替わった状況を作る
            newer.replace(source)
            return real_copyfile(src, dst)

        monkeypatch.setattr(
            "src.infrastructure.index_reembedder.shutil.copyfile", copy_after_source_replaced
        )
        output = tmp_path / "index.sqlite"

        summary = await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))

        assert summary.source_index_sha256 == _sha256(source)

    async def test_配布原本が読み取り専用でも書き換わらない(self, tmp_path: Path) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        original_bytes = source.read_bytes()
        source.chmod(0o444)
        output = tmp_path / "index.sqlite"

        try:
            await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))
            assert source.read_bytes() == original_bytes
        finally:
            source.chmod(0o644)

    async def test_埋め込みの途中で失敗したとき配布原本と既存の出力が変わらず一時ファイルが残らない(
        self, tmp_path: Path
    ) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))

        source_bytes_before = source.read_bytes()
        output_bytes_before = output.read_bytes()

        failing_embedder = _FakeEmbedder(_TARGET_MODEL, fail_on_call=1)
        with pytest.raises(RuntimeError, match="埋め込み API の呼び出しに失敗しました"):
            await reembed_index(source, output, failing_embedder)

        assert source.read_bytes() == source_bytes_before
        assert output.read_bytes() == output_bytes_before
        leftover_temps = list(tmp_path.glob("*.tmp"))
        assert leftover_temps == []

    async def test_埋め込みの次元数が合わないときは置き換えず一時ファイルを消す(
        self, tmp_path: Path
    ) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))
        output_bytes_before = output.read_bytes()

        wrong_dim_embedder = _FakeEmbedder(_TARGET_MODEL, override_dimensions=512)
        with pytest.raises(ReembedVerificationError, match="次元数"):
            await reembed_index(source, output, wrong_dim_embedder)

        assert output.read_bytes() == output_bytes_before
        assert list(tmp_path.glob("*.tmp")) == []

    async def test_入力と出力が同じパスのときは拒否する(self, tmp_path: Path) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")

        with pytest.raises(ReembedError, match="同じパス"):
            await reembed_index(source, source, _FakeEmbedder(_TARGET_MODEL))

    async def test_配布原本が存在しないときはIndexNotFoundErrorになる(self, tmp_path: Path) -> None:
        with pytest.raises(IndexNotFoundError):
            await reembed_index(
                tmp_path / "missing.sqlite", tmp_path / "index.sqlite", _FakeEmbedder(_TARGET_MODEL)
            )


class TestVerifyReembeddedIndex:
    async def test_チャンク本文が改変されているときは検証に失敗する(self, tmp_path: Path) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))

        conn = sqlite3.connect(output)
        conn.execute("UPDATE chunks SET chunk_text = '改変された本文' WHERE id = 1")
        conn.commit()
        conn.close()

        with pytest.raises(ReembedVerificationError, match="チャンク"):
            verify_reembedded_index(
                source,
                output,
                expected_model=_TARGET_MODEL,
                expected_source_sha256=_sha256(source),
            )

    async def test_ブロック件数が合わないときは検証に失敗する(self, tmp_path: Path) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))

        conn = sqlite3.connect(output)
        conn.execute("DELETE FROM chunks WHERE block_id = 'blk-2'")
        conn.execute("DELETE FROM blocks WHERE id = 'blk-2'")
        conn.commit()
        conn.close()

        with pytest.raises(ReembedVerificationError, match="ブロック"):
            verify_reembedded_index(
                source,
                output,
                expected_model=_TARGET_MODEL,
                expected_source_sha256=_sha256(source),
            )

    async def test_インデックスが欠けているときは検証に失敗する(self, tmp_path: Path) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))

        conn = sqlite3.connect(output)
        conn.execute("DROP INDEX chunks_block_id_idx")
        conn.commit()
        conn.close()

        with pytest.raises(ReembedVerificationError, match="chunks_block_id_idx"):
            verify_reembedded_index(
                source,
                output,
                expected_model=_TARGET_MODEL,
                expected_source_sha256=_sha256(source),
            )

    async def test_source_index_sha256が一致しないときは検証に失敗する(
        self, tmp_path: Path
    ) -> None:
        source = _create_source_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        await reembed_index(source, output, _FakeEmbedder(_TARGET_MODEL))

        with pytest.raises(ReembedVerificationError, match="source_index_sha256"):
            verify_reembedded_index(
                source,
                output,
                expected_model=_TARGET_MODEL,
                expected_source_sha256="0" * 64,
            )
