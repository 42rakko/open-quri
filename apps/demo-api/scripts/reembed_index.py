"""配布された教材索引（index.sqlite）の埋め込みだけを付け直す CLI

使い方（apps/demo-api から）:

    LLM_PROVIDER=bedrock AWS_PROFILE=lecture-practical-ai-engineering \\
        uv run python scripts/reembed_index.py \\
        --input data/index.distributed.sqlite --output data/index.sqlite

配布原本は読み取り専用で開き、書き換えない。一時ファイルで全件の埋め込みと検証を終えてから
出力先に置き換えるため、途中で失敗しても原本と既存の索引を壊さない。
"""

import argparse
import asyncio
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import AgentSettings  # noqa: E402
from src.infrastructure.index_db import (  # noqa: E402
    IndexNotFoundError,
    IndexSchemaMismatchError,
)
from src.infrastructure.index_reembedder import ReembedError, reembed_index  # noqa: E402
from src.infrastructure.llm_provider import create_llm_provider  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="配布された index.sqlite のチャンク本文を保ち、埋め込みだけを付け直す"
    )
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="配布原本の index.sqlite のパス（例: data/index.distributed.sqlite）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="再埋め込み後の index.sqlite の出力先パス（例: data/index.sqlite）",
    )
    args = parser.parse_args(argv)

    try:
        embedder = create_llm_provider(AgentSettings()).create_embedder()
    except RuntimeError as e:
        print(f"エラー: {e}\nチャンクの埋め込みの生成に認証情報が必要です。", file=sys.stderr)
        return 1

    try:
        summary = asyncio.run(reembed_index(args.input, args.output, embedder))
    except (IndexNotFoundError, IndexSchemaMismatchError, ReembedError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(
        f"索引を再埋め込みしました: {args.output}\n"
        f"  埋め込み:  {summary.embedding_model.name}（{summary.embedding_model.dimensions} 次元）\n"
        f"  原本SHA:   {summary.source_index_sha256}\n"
        f"  blocks:    {summary.blocks}\n"
        f"  chunks:    {summary.chunks}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
