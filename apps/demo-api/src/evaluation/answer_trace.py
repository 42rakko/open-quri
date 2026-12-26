"""demo-api のトレースから、SSE にない引用のブロックとトークン数を読む

demo-api は別のプロセスで手で起動するため、QURI_TRACE などの指定ミスもここで見分ける。
"""

import json
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from src.evaluation.errors import MeasurementSetupError


@dataclass(frozen=True)
class AnswerTrace:
    """1 問ぶんのトレースのうち、測定に使う項目"""

    model: str
    system_prompt_sha256: str
    answer_type: str | None
    cited_block_ids: tuple[UUID, ...]
    input_tokens: int
    output_tokens: int
    embedding_input_tokens: int | None


def ensure_unused_trace_file(path: Path) -> None:
    """トレースファイルに、前の測定の行が残っていないことを確かめる。

    Raises:
        MeasurementSetupError: ファイルが空でない
    """
    if path.exists() and path.stat().st_size > 0:
        raise MeasurementSetupError(
            f"トレースファイルが空ではありません: {path}\n"
            "QURI_TRACE_FILE に新しいファイルを指定して、demo-api を起動し直してください"
        )


def read_answer_trace(path: Path, sequence_id: UUID, index_path: Path) -> AnswerTrace:
    """最後まで答えた質問のトレースを、sequence_id で探して読む。

    demo-api は完了のイベントより先にトレースを書くので、見つからなければ設定の誤りになる。

    Raises:
        MeasurementSetupError: 行がないか、index_path とは別の索引で答えている
    """
    lines = path.read_text(encoding="utf-8").split("\n") if path.exists() else []
    traces = (json.loads(line) for line in lines if line)
    trace = next((t for t in traces if t["sequence_id"] == str(sequence_id)), None)
    if trace is None:
        raise MeasurementSetupError(
            f"回答のトレースが見つかりません: {path}\n"
            "demo-api を QURI_TRACE=1 と、このファイルを指す QURI_TRACE_FILE で起動してください"
        )
    used_index = Path(trace["versions"]["index"]["path"]).resolve()
    if used_index != index_path.resolve():
        raise MeasurementSetupError(
            f"demo-api が別の索引を使っています（demo-api: {used_index}、"
            f"測定: {index_path.resolve()}）"
        )
    return AnswerTrace(
        model=trace["versions"]["model"],
        system_prompt_sha256=trace["versions"]["system_prompt_sha256"],
        answer_type=trace["answer_basis"].get("answer_type"),
        cited_block_ids=tuple(UUID(citation["block_id"]) for citation in trace["citations"]),
        input_tokens=trace["usage"]["input_tokens"],
        output_tokens=trace["usage"]["output_tokens"],
        embedding_input_tokens=trace["embedding_input_tokens"],
    )
