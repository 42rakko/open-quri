"""問題の候補に、正解を見ないで答える CLI

使い方（apps/demo-api から）:

    uv run python scripts/answer_questions_blind.py lecture-04

確認（review_questions.py）をすると正解を知ってしまうので、その前に行う。正誤は最後まで表示しない。
1 問ごとに保存するので、Ctrl-C でやめても、もう一度動かせば続きから始まる。
"""

import argparse
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.quiz_authoring.blind_answers import (  # noqa: E402
    BlindAnswer,
    render_for_answer,
    unanswered,
)
from src.quiz_authoring.candidates import CandidateSet, YesNo  # noqa: E402
from src.quiz_authoring.errors import QuizAuthoringError  # noqa: E402
from src.quiz_authoring.files import append_record, load_document, load_records  # noqa: E402
from src.quiz_authoring.paths import DEFAULT_ROOT, QuizPaths  # noqa: E402

_ANSWERS: dict[str, YesNo] = {"y": "yes", "n": "no"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="問題の候補に、正解を見ないで答える")
    parser.add_argument("lecture", help="講義の slug（例: lecture-04）")
    parser.add_argument("--data", type=Path, default=DEFAULT_ROOT, help="問題づくりのデータの場所")
    parser.add_argument("--seed", type=int, default=0, help="問題を混ぜる乱数のシード")
    args = parser.parse_args(argv)
    paths = QuizPaths(args.data, args.lecture)

    try:
        candidates = load_document(paths.candidates, CandidateSet).candidates
        answers = load_records(paths.blind_answers, BlindAnswer)
        remaining = unanswered(candidates, answers, seed=args.seed)
        print(
            "分からなくても、どちらかを選んでください。Ctrl-C でやめると、続きは次に始められます。"
        )
        for number, candidate in enumerate(remaining, start=1):
            print(f"\n===== 残り {len(remaining) - number + 1} 問 =====")
            print(f"{render_for_answer(candidate)}\n")
            answer = BlindAnswer(
                question_id=candidate.question_id,
                statement=candidate.statement,
                answer=_ask_answer(),
            )
            append_record(paths.blind_answers, answer)
    except QuizAuthoringError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nここまでの回答を保存しました。もう一度動かすと、続きから始まります。")
        return 0

    print("\nすべての問題に答えました。確認（review_questions.py）を始められます。")
    return 0


def _ask_answer() -> YesNo:
    while (key := input("はい なら y、いいえ なら n: ").strip().lower()) not in _ANSWERS:
        pass
    return _ANSWERS[key]


if __name__ == "__main__":
    raise SystemExit(main())
