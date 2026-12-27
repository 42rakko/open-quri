"""確認済みの問題を、出題用と検証用のファイルに書き出す CLI

使い方（apps/demo-api から）:

    uv run python scripts/export_questions.py lecture-04

一度分けた組はあとから入れ替えないので、既にファイルがあれば書き出さない。
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.quiz_authoring.candidates import CandidateSet  # noqa: E402
from src.quiz_authoring.errors import QuizAuthoringError  # noqa: E402
from src.quiz_authoring.files import create_document, load_document, load_records  # noqa: E402
from src.quiz_authoring.paths import DEFAULT_ROOT, QuizPaths  # noqa: E402
from src.quiz_authoring.question_split import split_questions  # noqa: E402
from src.quiz_authoring.questions import QuestionSet, topics_short_of_questions  # noqa: E402
from src.quiz_authoring.reviews import Review, unreviewed, usable_candidates  # noqa: E402
from src.quiz_authoring.topics import LectureTopics  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="確認済みの問題を書き出す")
    parser.add_argument("lecture", help="講義の slug（例: lecture-04）")
    parser.add_argument("--data", type=Path, default=DEFAULT_ROOT, help="問題づくりのデータの場所")
    parser.add_argument("--seed", type=int, default=0, help="問題を分ける乱数のシード")
    args = parser.parse_args(argv)
    paths = QuizPaths(args.data, args.lecture)

    try:
        for path in (paths.questions, paths.validation):
            if path.exists():
                raise QuizAuthoringError(f"既に書き出してあります: {path}")
        topics = load_document(paths.topics, LectureTopics)
        candidates = load_document(paths.candidates, CandidateSet).candidates
        reviews = load_records(paths.reviews, Review)
        if remaining := unreviewed(candidates, reviews, seed=args.seed):
            raise QuizAuthoringError(f"確認していない問題があと {len(remaining)} 問あります")
        split = split_questions(usable_candidates(candidates, reviews), topics, seed=args.seed)
        create_document(paths.questions, split.quiz)
        if split.validation is not None:
            create_document(paths.validation, split.validation)
    except QuizAuthoringError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(f"出題用: {paths.questions}\n{_describe(split.quiz)}")
    for name, count in topics_short_of_questions(split.quiz).items():
        print(f"注意: {name}は {count} 問しかないので、この講義の理解度チェックは受けられません")
    if split.validation is not None:
        print(f"検証用: {paths.validation}\n{_describe(split.validation)}")
    elif topics.has_validation_set:
        print("注意: 確認済みの問題が足りないので、検証用は作りません")
    return 0


def _describe(question_set: QuestionSet) -> str:
    counts = Counter((q.topic_slug, q.correct_answer) for q in question_set.questions)
    return "\n".join(
        f"  {topic.name}: はい {counts[topic.slug, 'yes']}、いいえ {counts[topic.slug, 'no']}"
        for topic in question_set.topics
    )


if __name__ == "__main__":
    raise SystemExit(main())
