"""教材索引の再埋め込み CLI（scripts/reembed_index.py）のテスト"""

import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import EndpointConnectionError

from scripts.reembed_index import main
from src.infrastructure.index_db import EmbeddingModel, create_index_schema
from src.infrastructure.retrieval.sqlite_retriever import _embedding_to_blob

_SOURCE_MODEL = EmbeddingModel(name="text-embedding-3-small", dimensions=4)
_TARGET_MODEL = EmbeddingModel(name="amazon.titan-embed-text-v2:0", dimensions=1024)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """開発者の .env や環境変数のキーを読まないようにする"""
    monkeypatch.chdir(tmp_path)
    for name in ("LLM_PROVIDER", "OPENAI_API_KEY", "GEMINI_API_KEY", "AWS_PROFILE"):
        monkeypatch.delenv(name, raising=False)


def _create_minimal_index(path: Path) -> Path:
    conn = sqlite3.connect(path)
    try:
        create_index_schema(conn, embedding_model=_SOURCE_MODEL)
        conn.execute("INSERT INTO courses (slug, title, position) VALUES ('ai', 'AI', 0)")
        conn.execute(
            "INSERT INTO lectures (course_slug, slug, title, position) VALUES ('ai', 'l1', 'L1', 0)"
        )
        conn.execute(
            "INSERT INTO materials (id, course_slug, lecture_slug, title, file_name, visible, position) "
            "VALUES ('m1', 'ai', 'l1', 'M1', 'm1.pdf', 1, 0)"
        )
        conn.execute(
            "INSERT INTO blocks (id, material_id, block_number, content, page_number) "
            "VALUES ('b1', 'm1', 1, 'テスト本文', 1)"
        )
        conn.execute(
            "INSERT INTO chunks (block_id, chunk_idx, chunk_text, embedding) "
            "VALUES ('b1', 0, 'テスト本文', ?)",
            (_embedding_to_blob([0.1, 0.2, 0.3, 0.4]),),
        )
        conn.commit()
    finally:
        conn.close()
    return path


class _FakeEmbedder:
    model = _TARGET_MODEL

    async def embed(self, text: str) -> list[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * self.model.dimensions for _ in texts]


class TestReembedIndexScript:
    def test_API接続失敗を表示し既存の索引を保つ(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        source = _create_minimal_index(tmp_path / "index.distributed.sqlite")
        original = source.read_bytes()
        output = tmp_path / "index.sqlite"
        output.write_bytes(b"existing")

        class FailingEmbedder(_FakeEmbedder):
            async def embed_batch(self, _texts: list[str]) -> list[list[float]]:
                raise EndpointConnectionError(endpoint_url="https://bedrock.example")

        provider = MagicMock()
        provider.create_embedder.return_value = FailingEmbedder()
        monkeypatch.setattr("scripts.reembed_index.create_llm_provider", lambda _s: provider)

        assert main(["--input", str(source), "--output", str(output)]) == 1
        err = capsys.readouterr().err
        assert "埋め込みの生成に失敗しました" in err
        assert "bedrock.example" in err
        assert source.read_bytes() == original
        assert output.read_bytes() == b"existing"
        assert not list(tmp_path.glob(".index.sqlite.*.tmp"))

    def test_Bedrockで存在しないAWS_PROFILEならログイン方法を示して失敗する(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        tmp_path: Path,
    ) -> None:
        monkeypatch.setenv("LLM_PROVIDER", "bedrock")
        monkeypatch.setenv("AWS_PROFILE", "no-such-profile")
        source = _create_minimal_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"

        exit_code = main(["--input", str(source), "--output", str(output)])

        assert exit_code == 1
        err = capsys.readouterr().err
        assert "no-such-profile" in err
        assert "aws sso login" in err
        assert not output.exists()

    def test_入力と出力が同じパスなら失敗する(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        tmp_path: Path,
    ) -> None:
        source = _create_minimal_index(tmp_path / "index.distributed.sqlite")
        fake_provider = MagicMock()
        fake_provider.create_embedder.return_value = _FakeEmbedder()
        monkeypatch.setattr("scripts.reembed_index.create_llm_provider", lambda _s: fake_provider)

        exit_code = main(["--input", str(source), "--output", str(source)])

        assert exit_code == 1
        assert "同じパス" in capsys.readouterr().err

    def test_再埋め込みに成功して件数とモデルを表示する(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        tmp_path: Path,
    ) -> None:
        source = _create_minimal_index(tmp_path / "index.distributed.sqlite")
        output = tmp_path / "index.sqlite"
        fake_provider = MagicMock()
        fake_provider.create_embedder.return_value = _FakeEmbedder()
        monkeypatch.setattr("scripts.reembed_index.create_llm_provider", lambda _s: fake_provider)

        exit_code = main(["--input", str(source), "--output", str(output)])

        assert exit_code == 0
        out = capsys.readouterr().out
        assert str(output) in out
        assert _TARGET_MODEL.name in out
        assert "chunks:    1" in out
        assert output.exists()
