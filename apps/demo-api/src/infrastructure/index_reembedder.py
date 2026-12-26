"""配布された index.sqlite のチャンク本文を保ち、埋め込みだけを付け直す

配布原本は読み取り専用で開き、書き換えない。一時ファイルに複製して埋め込みと
index_meta を更新し、整合性を検証してから出力先へ置き換える。
"""

import hashlib
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from src.infrastructure.embeddings import Embedder
from src.infrastructure.index_db import EmbeddingModel, connect_index, get_index_meta
from src.infrastructure.retrieval.sqlite_retriever import _blob_to_embedding, _embedding_to_blob

_EMBED_BATCH_SIZE = 100
_REQUIRED_INDEXES = frozenset({"blocks_material_id_idx", "chunks_block_id_idx"})


class ReembedError(Exception):
    """索引の再埋め込みに失敗した"""


class ReembedVerificationError(ReembedError):
    """再埋め込み後の索引の検証に失敗した"""


@dataclass(frozen=True)
class ReembedSummary:
    """再埋め込みの実行結果"""

    blocks: int
    chunks: int
    embedding_model: EmbeddingModel
    source_index_sha256: str


def _sha256_file(path: Path) -> str:
    """ファイルの SHA-256 ハッシュ値を 16 進文字列で返す"""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_reembedded_index(
    source_path: Path,
    candidate_path: Path,
    *,
    expected_model: EmbeddingModel,
    expected_source_sha256: str,
) -> tuple[int, int]:
    """再埋め込み後の一時索引が配布原本と整合しているかを検証する。

    Returns:
        (ブロック件数, チャンク件数)

    Raises:
        ReembedVerificationError: ブロック・チャンク・次元数・メタデータ・インデックスのいずれかが不一致
    """
    src_conn = connect_index(source_path)
    cand_conn = connect_index(candidate_path)
    try:
        src_blocks = src_conn.execute(
            "SELECT id, material_id, block_number, content, page_number FROM blocks ORDER BY id"
        ).fetchall()
        cand_blocks = cand_conn.execute(
            "SELECT id, material_id, block_number, content, page_number FROM blocks ORDER BY id"
        ).fetchall()
        if cand_blocks != src_blocks:
            raise ReembedVerificationError(
                f"ブロックの内容が配布原本と一致しません "
                f"(source={len(src_blocks)}, candidate={len(cand_blocks)})"
            )

        src_chunks = src_conn.execute(
            "SELECT id, block_id, chunk_idx, chunk_text FROM chunks ORDER BY id"
        ).fetchall()
        cand_chunks = cand_conn.execute(
            "SELECT id, block_id, chunk_idx, chunk_text FROM chunks ORDER BY id"
        ).fetchall()
        if cand_chunks != src_chunks:
            raise ReembedVerificationError(
                f"チャンクの内容が配布原本と一致しません "
                f"(source={len(src_chunks)}, candidate={len(cand_chunks)})"
            )

        for chunk_id, blob in cand_conn.execute(
            "SELECT id, embedding FROM chunks ORDER BY id"
        ).fetchall():
            dims = len(_blob_to_embedding(blob))
            if dims != expected_model.dimensions:
                raise ReembedVerificationError(
                    f"チャンク id={chunk_id} の埋め込み次元数が一致しません "
                    f"(found={dims}, expected={expected_model.dimensions})"
                )

        src_schema = get_index_meta(src_conn, "schema_version")
        cand_schema = get_index_meta(cand_conn, "schema_version")
        if cand_schema != src_schema:
            raise ReembedVerificationError(
                f"schema_version が配布原本と一致しません (found={cand_schema!r}, expected={src_schema!r})"
            )

        cand_model = get_index_meta(cand_conn, "embedding_model")
        cand_dims = get_index_meta(cand_conn, "embedding_dimensions")
        if cand_model != expected_model.name or cand_dims != str(expected_model.dimensions):
            raise ReembedVerificationError(
                "index_meta の埋め込みモデル情報が一致しません "
                f"(found=({cand_model!r}, {cand_dims!r}), "
                f"expected=({expected_model.name!r}, {str(expected_model.dimensions)!r}))"
            )

        cand_sha = get_index_meta(cand_conn, "source_index_sha256")
        if cand_sha != expected_source_sha256:
            raise ReembedVerificationError(
                "index_meta の source_index_sha256 が一致しません "
                f"(found={cand_sha!r}, expected={expected_source_sha256!r})"
            )

        indexes = {
            row[0]
            for row in cand_conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        missing_indexes = sorted(_REQUIRED_INDEXES - indexes)
        if missing_indexes:
            raise ReembedVerificationError(
                f"必要なインデックスが存在しません: {', '.join(missing_indexes)}"
            )

        return len(cand_blocks), len(cand_chunks)
    finally:
        src_conn.close()
        cand_conn.close()


async def reembed_index(
    source_path: Path,
    output_path: Path,
    embedder: Embedder,
) -> ReembedSummary:
    """配布原本の index.sqlite を複製し、チャンクの埋め込みだけを付け直して出力する。

    再試行は独自のループを書かず、embedder が保持するクライアントの設定に任せる。
    """
    if source_path.resolve() == output_path.resolve():
        raise ReembedError(
            f"入力と出力に同じパスは指定できません（配布原本を保護するため）: {source_path}"
        )

    # 配布原本の存在とスキーマバージョンを読み取り専用で先に検証する
    src_conn = connect_index(source_path)
    src_conn.close()

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(
        dir=output_path.parent,
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        delete=False,
    ) as tmp_file:
        tmp_path = Path(tmp_file.name)

    try:
        # 配布原本が読み取り専用（0444 等）でも一時ファイルへ書き込めるよう中身だけを複製する
        shutil.copyfile(source_path, tmp_path)
        # 記録するハッシュ値が、実際に使う中身と必ず一致するよう、複製した後のファイルから求める
        source_sha256 = _sha256_file(tmp_path)

        conn = sqlite3.connect(tmp_path)
        try:
            chunk_rows: list[tuple[int, str]] = conn.execute(
                "SELECT id, chunk_text FROM chunks ORDER BY id"
            ).fetchall()

            updates: list[tuple[bytes, int]] = []
            for start in range(0, len(chunk_rows), _EMBED_BATCH_SIZE):
                batch = chunk_rows[start : start + _EMBED_BATCH_SIZE]
                try:
                    embeddings = await embedder.embed_batch([text for _, text in batch])
                # 今使うのは Bedrock だけなので、その SDK の例外だけを扱う。ほかのプロバイダは必要になったときに足す
                except (BotoCoreError, ClientError) as e:
                    raise ReembedError(f"埋め込みの生成に失敗しました: {e}") from e
                if len(embeddings) != len(batch):
                    raise ReembedVerificationError(
                        f"埋め込みの戻り件数が一致しません (found={len(embeddings)}, expected={len(batch)})"
                    )
                for (chunk_id, _), embedding in zip(batch, embeddings, strict=True):
                    if len(embedding) != embedder.model.dimensions:
                        raise ReembedVerificationError(
                            f"チャンク id={chunk_id} の埋め込み次元数が一致しません "
                            f"(found={len(embedding)}, expected={embedder.model.dimensions})"
                        )
                    updates.append((_embedding_to_blob(embedding), chunk_id))

            conn.executemany("UPDATE chunks SET embedding = ? WHERE id = ?", updates)
            meta_updates = {
                "embedding_model": embedder.model.name,
                "embedding_dimensions": str(embedder.model.dimensions),
                "source_index_sha256": source_sha256,
            }
            for key, value in meta_updates.items():
                conn.execute(
                    "INSERT INTO index_meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )
            conn.commit()
        finally:
            conn.close()

        block_count, chunk_count = verify_reembedded_index(
            source_path,
            tmp_path,
            expected_model=embedder.model,
            expected_source_sha256=source_sha256,
        )
        tmp_path.replace(output_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    return ReembedSummary(
        blocks=block_count,
        chunks=chunk_count,
        embedding_model=embedder.model,
        source_index_sha256=source_sha256,
    )
