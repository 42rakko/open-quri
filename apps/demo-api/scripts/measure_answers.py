"""起動中の demo-api に評価用質問セットを送り、速さ・費用・正しさを測る CLI

使い方（apps/demo-api から）:

    # 1. 測定ごとに新しいトレースファイルを指定して、demo-api を起動する
    QURI_TRACE=1 QURI_TRACE_FILE=data/evaluation/run1.trace.jsonl \\
        AWS_PROFILE=lecture-practical-ai-engineering \\
        uv run uvicorn "src.main:create_app" --factory --host 127.0.0.1 --port 8001

    # 2. 別のターミナルで測る
    AWS_PROFILE=lecture-practical-ai-engineering uv run python scripts/measure_answers.py \\
        data/evaluation/questions.json \\
        --trace data/evaluation/run1.trace.jsonl --output data/evaluation/run1.jsonl

結果は回答の本文を含むので data/ に置き、コミットしない。
"""

import argparse
import asyncio
import hashlib
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import httpx

# scripts/ から直接実行できるよう、apps/demo-api をパスに追加する
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import AgentSettings  # noqa: E402
from src.evaluation.answer_request import CompletedReply, FailedReply, ask_question  # noqa: E402
from src.evaluation.answer_trace import ensure_unused_trace_file, read_answer_trace  # noqa: E402
from src.evaluation.errors import MeasurementSetupError  # noqa: E402
from src.evaluation.index_check import find_index_mismatches  # noqa: E402
from src.evaluation.judge import create_bedrock_judge  # noqa: E402
from src.evaluation.measurement import AnyQuestion, measure  # noqa: E402
from src.evaluation.question_set import (  # noqa: E402
    QuestionSet,
    QuestionSetError,
    load_question_set,
)
from src.evaluation.report import format_report  # noqa: E402
from src.evaluation.results import (  # noqa: E402
    IndexCondition,
    MeasurementConditions,
    QuestionResult,
    ResultFileError,
    ResultWriter,
    read_measurement,
)
from src.infrastructure.index_db import (  # noqa: E402
    IndexNotFoundError,
    IndexSchemaMismatchError,
    connect_index,
    get_index_meta,
)

_DEFAULT_JUDGE_MODEL = "us.amazon.nova-lite-v1:0"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="評価用質問セットで demo-api の回答を測る")
    parser.add_argument("question_set", type=Path, help="質問セットの JSON のパス")
    parser.add_argument(
        "--trace", type=Path, required=True, help="demo-api の QURI_TRACE_FILE と同じファイル"
    )
    parser.add_argument("--output", type=Path, required=True, help="結果の JSONL の出力先")
    parser.add_argument(
        "--index", type=Path, default=Path("data/index.sqlite"), help="demo-api が使う教材索引"
    )
    parser.add_argument("--base-url", default="http://localhost:8001", help="demo-api の URL")
    parser.add_argument("--judge-model", default=_DEFAULT_JUDGE_MODEL, help="Judge のモデル ID")
    parser.add_argument("--timeout", type=float, default=90, help="1 問の制限時間（秒）")
    args = parser.parse_args(argv)

    try:
        question_set = load_question_set(args.question_set)
        index = _check_index(question_set, args.index)
        ensure_unused_trace_file(args.trace)
        judge = create_bedrock_judge(args.judge_model, AgentSettings().aws_region)
        conditions = MeasurementConditions(
            measured_at=datetime.now().astimezone(),
            commit=_current_commit(),
            question_set_sha256=hashlib.sha256(args.question_set.read_bytes()).hexdigest(),
            index=index,
            judge=judge.settings,
        )
        writer = ResultWriter(args.output, conditions)

        def ask(question: AnyQuestion) -> CompletedReply | FailedReply:
            return asyncio.run(_ask(args.base_url, question, args.timeout))

        results = measure(
            question_set.questions,
            ask=ask,
            read_trace=lambda sequence_id: read_answer_trace(args.trace, sequence_id, args.index),
            judge=judge.judge,
        )
        for number, result in enumerate(results, start=1):
            writer.append(result)
            print(f"{number}/{len(question_set.questions)} {_progress(result)}", flush=True)
        report = format_report(read_measurement(args.output))
    except (
        QuestionSetError,
        IndexNotFoundError,
        IndexSchemaMismatchError,
        MeasurementSetupError,
        ResultFileError,
    ) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(f"\n結果を保存しました: {args.output}\n\n{report}")
    return 0


def _check_index(question_set: QuestionSet, path: Path) -> IndexCondition:
    conn = connect_index(path)
    try:
        mismatches = find_index_mismatches(question_set, conn)
        if mismatches:
            problems = "\n".join(f"  {mismatch}" for mismatch in mismatches)
            raise MeasurementSetupError(f"質問セットと索引が合いません\n{problems}")
        return IndexCondition(
            path=str(path.resolve()),
            source_index_sha256=question_set.source_index_sha256,
            embedding_model=get_index_meta(conn, "embedding_model") or "",
        )
    finally:
        conn.close()


def _current_commit() -> str:
    """測定したコードの版。未コミットの変更があれば -dirty を付ける"""
    command = ["git", "describe", "--always", "--dirty", "--abbrev=40", "--exclude=*"]
    try:
        done = subprocess.run(
            command, cwd=Path(__file__).parent, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError) as e:
        raise MeasurementSetupError(f"コミット ID を取得できません: {e}") from e
    return done.stdout.strip()


def _open_client(base_url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url)


async def _ask(
    base_url: str, question: AnyQuestion, timeout_s: float
) -> CompletedReply | FailedReply:
    async with _open_client(base_url) as client:
        return await ask_question(client, question.question, question.scope, timeout_s=timeout_s)


def _progress(result: QuestionResult) -> str:
    if result.outcome == "failed":
        return f"{result.question.id}: 失敗（{result.reason}）"
    judgement = result.judgement
    if judgement.outcome == "ungraded":
        verdict = f"採点不能（{judgement.reason}）"
    else:
        verdict = "○" if judgement.passed else "×"
    return f"{result.question.id}: {verdict} {result.answer.completed_s:.1f} 秒"


if __name__ == "__main__":
    raise SystemExit(main())
