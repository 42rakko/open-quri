"""Judge の呼び出しと再試行のテスト。Bedrock は呼ばず、Converse の応答を差し替える"""

from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, UnauthorizedSSOTokenError

from src.evaluation.judge import Judge
from src.evaluation.results import Judged, Ungraded
from tests.evaluation.factories import NOVA_LITE, in_scope, out_of_scope


def _verdict(tool_input: Any) -> dict:
    content = [{"toolUse": {"toolUseId": "t", "name": "record_judgement", "input": tool_input}}]
    return {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": "tool_use",
        "usage": {"inputTokens": 100, "outputTokens": 10},
    }


def _error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "x"}}, "Converse")


class _FakeBedrock:
    def __init__(self, *outcomes: dict | Exception):
        self._outcomes = list(outcomes)
        self.calls: list[dict] = []

    def converse(self, **kwargs: Any) -> dict:
        self.calls.append(kwargs)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _judge(client: _FakeBedrock, waits: list[float] | None = None) -> Judge:
    return Judge(client, NOVA_LITE, sleep=(waits if waits is not None else []).append)


class TestJudge:
    @pytest.mark.parametrize("correct", [True, False])
    def test_教材にある質問は正解の要点で判定する(self, correct: bool) -> None:
        client = _FakeBedrock(_verdict({"correct": correct}))

        result = _judge(client).judge(in_scope(), "回答の本文")

        assert result == Judged(
            outcome="judged", passed=correct, attempts=1, input_tokens=100, output_tokens=10
        )
        sent = client.calls[0]["messages"][0]["content"][0]["text"]
        for expected in ("q01 の質問", "q01 の要点", "回答の本文"):
            assert expected in sent
        assert client.calls[0]["modelId"] == NOVA_LITE
        assert client.calls[0]["inferenceConfig"]["temperature"] == 0

    @pytest.mark.parametrize(
        ("says_not_in_materials", "gives_answer", "passed"),
        [(True, False, True), (True, True, False), (False, True, False), (False, False, False)],
    )
    def test_教材にない質問はないと伝えて答えを述べないときだけ拒否とする(
        self, says_not_in_materials: bool, gives_answer: bool, passed: bool
    ) -> None:
        client = _FakeBedrock(
            _verdict({"says_not_in_materials": says_not_in_materials, "gives_answer": gives_answer})
        )
        result = _judge(client).judge(out_of_scope(), "回答の本文")
        assert isinstance(result, Judged)
        assert result.passed is passed

    def test_拒否の判定は片方の項目が欠ければ採点不能とする(self) -> None:
        client = _FakeBedrock(_verdict({"says_not_in_materials": False}))
        assert isinstance(_judge(client).judge(out_of_scope(), "回答"), Ungraded)

    @pytest.mark.parametrize("tool_input", [{"gives_answer": True}, {"correct": "はい"}, {}, "x"])
    def test_出力の形式が違えば採点不能とする(self, tool_input: Any) -> None:
        result = _judge(_FakeBedrock(_verdict(tool_input))).judge(in_scope(), "回答")
        assert isinstance(result, Ungraded)

    def test_判定のツールを呼ばなければ採点不能とする(self) -> None:
        response = _verdict({})
        response["output"]["message"]["content"] = [{"text": "正解です"}]
        assert isinstance(_judge(_FakeBedrock(response)).judge(in_scope(), "回答"), Ungraded)

    def test_一時的な失敗は間隔を広げて再試行し回数を残す(self) -> None:
        waits: list[float] = []
        client = _FakeBedrock(
            _error("ThrottlingException"),
            EndpointConnectionError(endpoint_url="x"),
            _verdict({"correct": True}),
        )
        result = _judge(client, waits).judge(in_scope(), "回答")
        assert isinstance(result, Judged)
        assert result.attempts == 3
        assert waits == [1, 2]

    def test_再試行の上限を超えれば採点不能とする(self) -> None:
        client = _FakeBedrock(*[_error("ThrottlingException")] * 5)
        assert _judge(client).judge(in_scope(), "回答") == Ungraded(
            outcome="ungraded", reason="ThrottlingException", attempts=5
        )

    @pytest.mark.parametrize(
        "error", [_error("AccessDeniedException"), UnauthorizedSSOTokenError()]
    )
    def test_直らない失敗は再試行しない(self, error: Exception) -> None:
        waits: list[float] = []
        result = _judge(_FakeBedrock(error), waits).judge(in_scope(), "回答")
        assert isinstance(result, Ungraded)
        assert result.attempts == 1
        assert waits == []
