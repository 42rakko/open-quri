"""評価用質問セットの形式と、索引との組み合わせを確かめる CLI

使い方（apps/demo-api から）:

    uv run python scripts/check_question_set.py data/evaluation/questions.json
"""

import argparse
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.evaluation.index_check import find_index_mismatches  # noqa: E402
from src.evaluation.question_set import QuestionSetError, load_question_set  # noqa: E402
from src.infrastructure.index_db import (  # noqa: E402
    IndexNotFoundError,
    IndexSchemaMismatchError,
    connect_index,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="評価用質問セットを確かめる")
    parser.add_argument("question_set", type=Path, help="質問セットの JSON のパス")
    parser.add_argument(
        "--index", type=Path, default=Path("data/index.sqlite"), help="測定に使う教材索引のパス"
    )
    args = parser.parse_args(argv)

    try:
        question_set = load_question_set(args.question_set)
        conn = connect_index(args.index)
    except (QuestionSetError, IndexNotFoundError, IndexSchemaMismatchError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    try:
        mismatches = find_index_mismatches(question_set, conn)
    finally:
        conn.close()
    if mismatches:
        print("エラー: 質問セットと索引が合いません", file=sys.stderr)
        for mismatch in mismatches:
            print(f"  {mismatch}", file=sys.stderr)
        return 1

    kinds = [question.kind for question in question_set.questions]
    print(
        f"質問セットに問題はありません: 全 {len(kinds)} 問"
        f"（in_scope {kinds.count('in_scope')}、out_of_scope {kinds.count('out_of_scope')}）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
