"""測定結果を集計して、Markdown の表で表示する CLI

使い方（apps/demo-api から）:

    uv run python scripts/summarize_measurement.py data/evaluation/run1.jsonl \\
        --human data/evaluation/run1.human.json
"""

import argparse
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.evaluation.human_grading import (  # noqa: E402
    HumanGradingError,
    agreement_with_judge,
    load_human_grading,
)
from src.evaluation.report import format_report  # noqa: E402
from src.evaluation.results import ResultFileError, read_measurement  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="測定結果を集計する")
    parser.add_argument("results", type=Path, help="測定結果の JSONL のパス")
    parser.add_argument("--human", type=Path, help="人手採点のパス（Judge との一致率を加える）")
    args = parser.parse_args(argv)

    try:
        measurement = read_measurement(args.results)
        agreement = (
            agreement_with_judge(load_human_grading(args.human), measurement.results)
            if args.human is not None
            else None
        )
    except (HumanGradingError, ResultFileError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(format_report(measurement, human_agreement=agreement))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
