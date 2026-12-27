"""問題の候補を、根拠と並べて 1 問ずつ確認する CLI

使い方（apps/demo-api から）:

    uv run python scripts/review_questions.py lecture-04

1 問ごとに保存するので、Ctrl-C でやめても、もう一度動かせば続きから始まる。
"""

import argparse
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.quiz_authoring.blind_answers import BlindAnswer, unanswered  # noqa: E402
from src.quiz_authoring.candidates import CandidateSet, QuestionCandidate  # noqa: E402
from src.quiz_authoring.errors import QuizAuthoringError  # noqa: E402
from src.quiz_authoring.files import append_record, load_document, load_records  # noqa: E402
from src.quiz_authoring.paths import DEFAULT_ROOT, QuizPaths  # noqa: E402
from src.quiz_authoring.reviews import (  # noqa: E402
    REJECTION_REASONS,
    Rejected,
    Review,
    Usable,
    render_for_review,
    summarize_reviews,
    unreviewed,
)
from src.quiz_authoring.topics import LectureTopics  # noqa: E402

_BACK = "b"
_VERDICTS: dict[str, Usable | Rejected] = {"y": Usable(kind="usable")} | {
    str(number): Rejected(kind="rejected", reason=reason)
    for number, reason in enumerate(REJECTION_REASONS, start=1)
}
_PROMPT = "\n".join(
    [
        "使う: y",
        *(f"使わない: {n}（{label}）" for n, label in enumerate(REJECTION_REASONS.values(), 1)),
        f"1 つ前に戻る: {_BACK}",
        "> ",
    ]
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="問題の候補を 1 問ずつ確認する")
    parser.add_argument("lecture", help="講義の slug（例: lecture-04）")
    parser.add_argument("--data", type=Path, default=DEFAULT_ROOT, help="問題づくりのデータの場所")
    parser.add_argument("--seed", type=int, default=0, help="問題を混ぜる乱数のシード")
    args = parser.parse_args(argv)
    paths = QuizPaths(args.data, args.lecture)

    try:
        candidates = load_document(paths.candidates, CandidateSet).candidates
        _require_blind_answers(paths, candidates, args.seed)
        reviews = load_records(paths.reviews, Review)
        try:
            _review_all(paths, unreviewed(candidates, reviews, seed=args.seed))
        except (EOFError, KeyboardInterrupt):
            print("\nここまでの確認を保存しました。もう一度動かすと、続きから始まります。")
        print(f"\n{summarize_reviews(candidates, load_records(paths.reviews, Review))}")
    except QuizAuthoringError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    return 0


def _require_blind_answers(
    paths: QuizPaths, candidates: tuple[QuestionCandidate, ...], seed: int
) -> None:
    """検証用を作る講義では、確認で正解を知る前に、全問に答えてあることを確かめる"""
    if not load_document(paths.topics, LectureTopics).has_validation_set:
        return
    answers = load_records(paths.blind_answers, BlindAnswer)
    if remaining := unanswered(candidates, answers, seed=seed):
        raise QuizAuthoringError(
            f"確認の前に、正解を見ないで答える問題があと {len(remaining)} 問あります。"
            f"answer_questions_blind.py {paths.lecture_slug} を先に動かしてください"
        )


def _review_all(paths: QuizPaths, remaining: list[QuestionCandidate]) -> None:
    position = 0
    while position < len(remaining):
        candidate = remaining[position]
        print(
            f"\n===== 残り {len(remaining) - position} 問 =====\n{render_for_review(candidate)}\n"
        )
        key = _ask()
        if key == _BACK:
            position = max(position - 1, 0)
            continue
        append_record(paths.reviews, Review.of(candidate, _VERDICTS[key]))
        position += 1


def _ask() -> str:
    while (key := input(_PROMPT).strip().lower()) not in {_BACK, *_VERDICTS}:
        pass
    return key


if __name__ == "__main__":
    raise SystemExit(main())
