"""demo-api に質問を送り、SSE から回答と時間を読むテスト"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from uuid import UUID

import httpx
import pytest

from src.evaluation.answer_request import CompletedReply, FailedReply, ask_question
from src.evaluation.errors import MeasurementSetupError
from src.evaluation.question_set import CourseScope, LectureScope

_SEQUENCE_ID = "20000000-0000-4000-8000-000000000001"
_SCOPE = CourseScope(type="course", course_slug="ai")
_TEXT = {"type": "text-delta", "id": "t"}
_SEQUENCE = {"type": "data-sequence", "data": {"sequenceId": _SEQUENCE_ID}}
_STOP = {"type": "finish", "reason": "stop"}


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class _Stream(httpx.AsyncByteStream):
    """(経過秒, イベント) を、時計を進めながら流す"""

    def __init__(self, clock: _Clock, events: list[tuple[float, dict]]):
        self._clock = clock
        self._events = events

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for elapsed, event in self._events:
            self._clock.now = 100.0 + elapsed
            yield f"data: {json.dumps(event)}\n\n".encode()
        yield b"data: [DONE]\n\n"


def _client(handler: Callable) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://demo-api")


async def _ask(events: list[tuple[float, dict]]) -> CompletedReply | FailedReply:
    clock = _Clock()
    async with _client(lambda _: httpx.Response(200, stream=_Stream(clock, events))) as client:
        return await ask_question(client, "質問", _SCOPE, timeout_s=5, clock=clock)


class TestAskQuestion:
    async def test_最初の本文までをTTFTとし終わりまでを完了時間とする(self) -> None:
        reply = await _ask(
            [
                (0.1, {"type": "start", "messageId": "m"}),
                (0.5, {"type": "tool-input-start", "toolCallId": "c", "toolName": "search"}),
                (1.5, {**_TEXT, "delta": "こん"}),
                (2.0, {**_TEXT, "delta": "にちは"}),
                (2.5, _SEQUENCE),
                (3.0, _STOP),
            ]
        )

        assert isinstance(reply, CompletedReply)
        assert reply.text == "こんにちは"
        assert reply.ttft_s == pytest.approx(1.5)
        assert reply.completed_s == pytest.approx(3.0)
        assert reply.sequence_id == UUID(_SEQUENCE_ID)

    async def test_質問と検索範囲を新しいスレッドとして送る(self) -> None:
        bodies: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/chat"
            bodies.append(json.loads(request.content))
            return httpx.Response(200, text="")

        scope = LectureScope(type="lecture", course_slug="ai", lecture_slug="lec-01")
        async with _client(handler) as client:
            await ask_question(client, "質問", scope, timeout_s=5)

        assert bodies[0]["message"] == "質問"
        assert bodies[0]["scope"] == {
            "type": "lecture",
            "course_slug": "ai",
            "lecture_slug": "lec-01",
        }
        assert "thread_id" not in bodies[0]

    async def test_エラーのイベントで終われば失敗とする(self) -> None:
        reply = await _ask(
            [
                (1.0, {**_TEXT, "delta": "途中"}),
                (2.0, {"type": "error", "errorCode": "generation_failed", "errorText": "x"}),
                (2.0, {"type": "finish", "reason": "error"}),
            ]
        )
        assert reply == FailedReply(reason="generation_failed")

    async def test_完了のイベントなしに切れれば失敗とする(self) -> None:
        assert isinstance(await _ask([(1.0, {**_TEXT, "delta": "途中"})]), FailedReply)

    async def test_本文が空なら失敗とする(self) -> None:
        assert isinstance(await _ask([(1.0, _SEQUENCE), (1.0, _STOP)]), FailedReply)

    async def test_制限時間を超えれば失敗とする(self) -> None:
        async def handler(_: httpx.Request) -> httpx.Response:
            await asyncio.sleep(5)
            return httpx.Response(200)

        async with _client(handler) as client:
            reply = await ask_question(client, "質問", _SCOPE, timeout_s=0.01)
        assert isinstance(reply, FailedReply)
        assert "timeout" in reply.reason

    async def test_途中で通信が切れれば失敗とする(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            raise httpx.RemoteProtocolError("closed")

        async with _client(handler) as client:
            assert isinstance(await ask_question(client, "質問", _SCOPE, timeout_s=5), FailedReply)

    async def test_サーバーの内部エラーは失敗とする(self) -> None:
        async with _client(lambda _: httpx.Response(500)) as client:
            reply = await ask_question(client, "質問", _SCOPE, timeout_s=5)
        assert reply == FailedReply(reason="HTTP 500")

    async def test_接続できなければ測定の設定の誤りとする(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        async with _client(handler) as client:
            with pytest.raises(MeasurementSetupError, match="demo-api"):
                await ask_question(client, "質問", _SCOPE, timeout_s=5)

    async def test_リクエストを拒まれれば測定の設定の誤りとする(self) -> None:
        async with _client(lambda _: httpx.Response(400, text="unknown scope")) as client:
            with pytest.raises(MeasurementSetupError, match="unknown scope"):
                await ask_question(client, "質問", _SCOPE, timeout_s=5)

    async def test_demo_apiの実際のSSEを読める(self, client: httpx.AsyncClient) -> None:
        scope = CourseScope(type="course", course_slug="ml-basics")
        reply = await ask_question(client, "質問", scope, timeout_s=30)
        assert isinstance(reply, CompletedReply)
        assert reply.text == "テスト応答です。"
