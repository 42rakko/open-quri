"""起動中の demo-api に 1 問を送り、SSE から回答の本文と時間を読む"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import httpx

from src.evaluation.errors import MeasurementSetupError
from src.evaluation.question_set import CourseScope, LectureScope


@dataclass(frozen=True)
class CompletedReply:
    """最後まで届いた回答。時間は、質問を送ってからの秒数"""

    text: str
    ttft_s: float
    completed_s: float
    sequence_id: UUID


@dataclass(frozen=True)
class FailedReply:
    """エラー、タイムアウト、途中の切断で、答えが返らなかった"""

    reason: str


async def ask_question(
    client: httpx.AsyncClient,
    question: str,
    scope: CourseScope | LectureScope,
    *,
    timeout_s: float,
    clock: Callable[[], float] = time.perf_counter,
) -> CompletedReply | FailedReply:
    """質問を新しいスレッドで送り、ストリームの終わりまで読む

    TTFT は、回答の本文（text-delta）が最初に届くまで。検索の過程のイベントは数えない。

    Raises:
        MeasurementSetupError: demo-api に接続できないか、リクエストを拒まれた
    """
    body = {
        "message": question,
        "request_token": str(uuid4()),
        "scope": scope.model_dump(),
    }
    try:
        async with asyncio.timeout(timeout_s):
            started = clock()
            # 全体の制限時間は asyncio.timeout で測る。httpx の既定（5 秒の無通信で打ち切り）は外す
            async with client.stream("POST", "/v1/chat", json=body, timeout=None) as response:
                if response.is_client_error:
                    detail = (await response.aread()).decode(errors="replace")
                    raise MeasurementSetupError(
                        f"demo-api が質問を受け付けませんでした（HTTP {response.status_code}）: {detail}"
                    )
                if not response.is_success:
                    return FailedReply(reason=f"HTTP {response.status_code}")
                return await _read_reply(_events(response), started, clock)
    except TimeoutError:
        return FailedReply(reason=f"timeout（{timeout_s:g} 秒）")
    except httpx.ConnectError as e:
        raise MeasurementSetupError(
            f"demo-api に接続できません（{client.base_url}）。起動しているか確かめてください"
        ) from e
    except httpx.TransportError as e:
        return FailedReply(reason=type(e).__name__)


async def _events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in response.aiter_lines():
        payload = line.removeprefix("data: ")
        if payload != line and payload != "[DONE]":
            yield json.loads(payload)


async def _read_reply(
    events: AsyncIterator[dict[str, Any]], started: float, clock: Callable[[], float]
) -> CompletedReply | FailedReply:
    text = ""
    ttft_s: float | None = None
    sequence_id: UUID | None = None
    finished = False
    async for event in events:
        match event:
            case {"type": "text-delta", "delta": delta}:
                if ttft_s is None:
                    ttft_s = clock() - started
                text += delta
            case {"type": "data-sequence", "data": {"sequenceId": value}}:
                sequence_id = UUID(value)
            case {"type": "error", "errorCode": code}:
                return FailedReply(reason=code)
            case {"type": "finish", "reason": "stop"}:
                finished = True
    completed_s = clock() - started
    if not finished or sequence_id is None:
        return FailedReply(reason="ストリームが完了のイベントの前に終わった")
    if ttft_s is None:
        return FailedReply(reason="回答の本文が空")
    return CompletedReply(
        text=text, ttft_s=ttft_s, completed_s=completed_s, sequence_id=sequence_id
    )
