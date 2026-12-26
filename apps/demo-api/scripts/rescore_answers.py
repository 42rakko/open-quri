"""保存済みの回答を、Judge で採点し直す CLI（回答は作り直さない）

使い方（apps/demo-api から）:

    # Judge を変えて、全問を採点し直す
    AWS_PROFILE=lecture-practical-ai-engineering uv run python scripts/rescore_answers.py \\
        data/evaluation/run1.jsonl --output data/evaluation/run1.nova-pro.jsonl \\
        --judge-model us.amazon.nova-pro-v1:0

    # 採点不能だった質問だけを、同じ Judge で埋める
    … --only-ungraded
"""

import argparse
import sys
from pathlib import Path

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import AgentSettings  # noqa: E402
from src.evaluation.errors import MeasurementSetupError  # noqa: E402
from src.evaluation.judge import create_bedrock_judge  # noqa: E402
from src.evaluation.measurement import rescore  # noqa: E402
from src.evaluation.report import format_report  # noqa: E402
from src.evaluation.results import (  # noqa: E402
    ResultFileError,
    ResultWriter,
    read_measurement,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="保存済みの回答を採点し直す")
    parser.add_argument("results", type=Path, help="測定結果の JSONL のパス")
    parser.add_argument("--output", type=Path, required=True, help="採点し直した結果の出力先")
    parser.add_argument("--judge-model", help="Judge のモデル ID（省略すると、元の測定と同じ）")
    parser.add_argument(
        "--only-ungraded", action="store_true", help="採点不能だった質問だけを採点する"
    )
    args = parser.parse_args(argv)

    try:
        measurement = read_measurement(args.results)
        before = measurement.conditions
        judge = create_bedrock_judge(
            args.judge_model or before.judge.model, AgentSettings().aws_region
        )
        if args.only_ungraded and judge.settings != before.judge:
            raise MeasurementSetupError(
                "元の測定と Judge のモデルかプロンプトが違います。1 つの結果に別の Judge の判定が"
                "混ざるので、--only-ungraded を外して全問を採点し直してください"
            )
        writer = ResultWriter(args.output, before.model_copy(update={"judge": judge.settings}))
        for result in rescore(
            measurement.results, judge=judge.judge, only_ungraded=args.only_ungraded
        ):
            writer.append(result)
        report = format_report(read_measurement(args.output))
    except (MeasurementSetupError, ResultFileError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(f"採点し直した結果を保存しました: {args.output}\n\n{report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
