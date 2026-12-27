"""教材のブロックから、理解度チェックの問題の候補を作る CLI

使い方（apps/demo-api から）:

    # トピックごとに、問題の元にできるブロックの数だけを見る
    uv run python scripts/generate_questions.py lecture-04 --count-only

    AWS_PROFILE=lecture-practical-ai-engineering \\
        uv run python scripts/generate_questions.py lecture-04

もう一度動かすと、まだ候補がないブロックの分だけを足す。
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import AgentSettings  # noqa: E402
from src.infrastructure.index_db import (  # noqa: E402
    IndexNotFoundError,
    IndexSchemaMismatchError,
    connect_index,
)
from src.quiz_authoring.candidates import CandidateSet  # noqa: E402
from src.quiz_authoring.errors import QuizAuthoringError  # noqa: E402
from src.quiz_authoring.files import load_document, replace_document  # noqa: E402
from src.quiz_authoring.generation import GenerationResult, generate_candidates  # noqa: E402
from src.quiz_authoring.paths import DEFAULT_ROOT, QuizPaths  # noqa: E402
from src.quiz_authoring.question_model import create_bedrock_question_model  # noqa: E402
from src.quiz_authoring.source_blocks import SourceBlock, load_source_blocks  # noqa: E402
from src.quiz_authoring.topics import LectureTopics  # noqa: E402

_DEFAULT_MODEL = "us.amazon.nova-lite-v1:0"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="理解度チェックの問題の候補を作る")
    parser.add_argument("lecture", help="講義の slug（例: lecture-04）")
    parser.add_argument("--data", type=Path, default=DEFAULT_ROOT, help="問題づくりのデータの場所")
    parser.add_argument(
        "--index", type=Path, default=Path("data/index.sqlite"), help="教材索引のパス"
    )
    parser.add_argument("--model", help=f"Bedrock のモデル ID（既定 {_DEFAULT_MODEL}）")
    parser.add_argument(
        "--count-only", action="store_true", help="元にできるブロックを数えるだけで、作らない"
    )
    args = parser.parse_args(argv)
    paths = QuizPaths(args.data, args.lecture)

    try:
        topics = load_document(paths.topics, LectureTopics)
        blocks = _load_blocks(args.index, topics)
        print(_describe_blocks(topics, blocks))
        if args.count_only:
            return 0
        before = _load_or_start(paths, topics, args.model)
        model = create_bedrock_question_model(before.model, AgentSettings().aws_region)
        result = generate_candidates(blocks, model=model, existing=before.candidates)
        after = before.model_copy(update={"candidates": (*before.candidates, *result.candidates)})
        replace_document(paths.candidates, after)
    except (QuizAuthoringError, IndexNotFoundError, IndexSchemaMismatchError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(f"\n{_describe_result(result, after)}\n\n候補を保存しました: {paths.candidates}")
    return 0


def _load_blocks(index: Path, topics: LectureTopics) -> list[SourceBlock]:
    conn = connect_index(index)
    try:
        return load_source_blocks(conn, topics)
    finally:
        conn.close()


def _load_or_start(paths: QuizPaths, topics: LectureTopics, model: str | None) -> CandidateSet:
    if not paths.candidates.exists():
        return CandidateSet(
            course_slug=topics.course_slug,
            lecture_slug=topics.lecture_slug,
            model=model or _DEFAULT_MODEL,
            candidates=(),
        )
    existing = load_document(paths.candidates, CandidateSet)
    if model is not None and model != existing.model:
        raise QuizAuthoringError(
            f"いまの候補は {existing.model} で作られています。モデルを変えるなら、"
            f"{paths.candidates} を別の場所に移してください"
        )
    return existing


def _describe_blocks(topics: LectureTopics, blocks: list[SourceBlock]) -> str:
    counts = Counter(block.topic_slug for block in blocks)
    lines = [f"  {topic.name}: {counts[topic.slug]}" for topic in topics.topics]
    return "\n".join([f"問題の元にできるブロック: {len(blocks)}", *lines])


def _describe_result(result: GenerationResult, after: CandidateSet) -> str:
    counts = Counter((c.topic_slug, c.correct_answer) for c in after.candidates)
    solved = sum(c.closed_book_answer == c.correct_answer for c in after.candidates)
    total = len(after.candidates)
    rate = f"（{solved / total:.0%}）" if total else ""
    lines = [
        f"試したブロック: {result.block_count}"
        f"（候補 {len(result.candidates)}、ふるいで除いた {result.rejected}、形式の誤り {result.malformed}）",
        f"候補の合計: {total} 問",
        *(
            f"  {slug}: はい {counts[slug, 'yes']}、いいえ {counts[slug, 'no']}"
            for slug in dict.fromkeys(c.topic_slug for c in after.candidates)
        ),
        f"教材なしの正答率: {solved}/{total}{rate}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
