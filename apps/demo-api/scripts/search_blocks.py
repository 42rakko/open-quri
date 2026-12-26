"""評価用質問セットの「期待するブロック」を、キーワードで探す CLI

使い方（apps/demo-api から）:

    uv run python scripts/search_blocks.py "勾配降下法 学習率" --lecture lecture-02

索引は読み取り専用で開く。内容がほぼ同じブロックは「同じ内容」としてまとめて表示する。
"""

import argparse
import asyncio
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.evaluation.block_search import Block, search_block_candidates  # noqa: E402
from src.infrastructure.index_db import (  # noqa: E402
    IndexNotFoundError,
    IndexSchemaMismatchError,
    connect_index,
)

_EXCERPT_CHARS = 120


def _describe(block: Block) -> str:
    page = f" p.{block.page_number}" if block.page_number is not None else ""
    return f"{block.id}  {block.lecture_slug}  {block.title}{page}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="期待するブロックをキーワードで探す")
    parser.add_argument("query", help="空白区切りのキーワード。どれか 1 つでも含むブロックを探す")
    parser.add_argument("--lecture", help="講義の slug で絞り込む（例: lecture-05）")
    parser.add_argument("--limit", type=int, default=10, help="表示する件数（既定 10）")
    parser.add_argument(
        "--index", type=Path, default=Path("data/index.sqlite"), help="教材索引のパス"
    )
    args = parser.parse_args(argv)

    try:
        conn = connect_index(args.index)
    except (IndexNotFoundError, IndexSchemaMismatchError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    try:
        candidates = asyncio.run(
            search_block_candidates(conn, args.query, lecture_slug=args.lecture, limit=args.limit)
        )
    finally:
        conn.close()

    if not candidates:
        print("見つかりませんでした。語を短くするか、別の言い方で探してください。")
    for candidate in candidates:
        print(_describe(candidate.block))
        print(f"    {' '.join(candidate.block.content.split())[:_EXCERPT_CHARS]}")
        for duplicate in candidate.near_duplicates:
            print(f"    同じ内容: {_describe(duplicate)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
