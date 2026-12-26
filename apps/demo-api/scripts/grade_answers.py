"""Judge の妥当性を確かめるために、回答の一部を人が ○× で採点する CLI

使い方（apps/demo-api から）:

    uv run python scripts/grade_answers.py data/evaluation/run1.jsonl \\
        --output data/evaluation/run1.human.json

Judge の判定は表示しない。Judge との一致率は、採点のあとで
summarize_measurement.py --human で確かめる。
"""

import argparse
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.evaluation.human_grading import (  # noqa: E402
    HumanGrade,
    HumanGrading,
    HumanGradingError,
    render_for_grading,
    sample_for_grading,
    save_human_grading,
)
from src.evaluation.results import ResultFileError, read_measurement  # noqa: E402

_VERDICTS = {"y": True, "n": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="回答の一部を人が採点する")
    parser.add_argument("results", type=Path, help="測定結果の JSONL のパス")
    parser.add_argument("--output", type=Path, required=True, help="採点の保存先")
    parser.add_argument("--per-kind", type=int, default=5, help="質問の種類ごとに採点する数")
    parser.add_argument("--seed", type=int, default=0, help="質問を選ぶ乱数のシード")
    args = parser.parse_args(argv)

    try:
        if args.output.exists():
            raise HumanGradingError(f"採点の保存先が既にあります: {args.output}")
        sample = sample_for_grading(
            read_measurement(args.results).results, seed=args.seed, per_kind=args.per_kind
        )
        grades = []
        for number, result in enumerate(sample, start=1):
            print(f"\n===== {number}/{len(sample)} =====\n{render_for_grading(result)}\n")
            grades.append(
                HumanGrade(
                    question_id=result.question.id,
                    sequence_id=result.answer.sequence_id,
                    passed=_ask_verdict(),
                )
            )
        save_human_grading(args.output, HumanGrading(seed=args.seed, grades=tuple(grades)))
    except (HumanGradingError, ResultFileError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\n採点をやめました。採点は保存していません", file=sys.stderr)
        return 1

    print(f"\n{len(grades)} 問の採点を保存しました: {args.output}")
    return 0


def _ask_verdict() -> bool:
    while (key := input("○ なら y、× なら n: ").strip().lower()) not in _VERDICTS:
        pass
    return _VERDICTS[key]


if __name__ == "__main__":
    raise SystemExit(main())
