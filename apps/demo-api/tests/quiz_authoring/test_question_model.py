"""Bedrock への問題づくりの依頼のテスト。Converse の応答を差し替える"""

from typing import Any

import pytest
from botocore.exceptions import ClientError, UnauthorizedSSOTokenError

from src.quiz_authoring.errors import QuizAuthoringError
from src.quiz_authoring.question_model import BedrockQuestionModel, StatementPair

_PAIR = {
    "true_statement": "正しい文",
    "true_explanation": "正しい理由",
    "false_statement": "誤りの文",
    "false_explanation": "誤りの理由",
}


class _FakeBedrock:
    def __init__(self, outcome: Any):
        self._outcome = outcome
        self.calls: list[dict] = []

    def converse(self, **kwargs: Any) -> dict:
        self.calls.append(kwargs)
        if isinstance(self._outcome, Exception):
            raise self._outcome
        name = kwargs["toolConfig"]["toolChoice"]["tool"]["name"]
        content = [{"toolUse": {"toolUseId": "t", "name": name, "input": self._outcome}}]
        return {"output": {"message": {"role": "assistant", "content": content}}}

    @property
    def sent(self) -> str:
        return str(self.calls[-1]["system"]) + str(self.calls[-1]["messages"])


def _model(client: _FakeBedrock) -> BedrockQuestionModel:
    return BedrockQuestionModel(client, "nova")


class TestWritePair:
    def test_教材を渡して正しい文と誤りの文の対を受け取る(self) -> None:
        client = _FakeBedrock(_PAIR)
        assert _model(client).write_pair("教材の本文") == StatementPair(**_PAIR)
        assert "教材の本文" in client.sent
        assert client.calls[0]["modelId"] == "nova"

    @pytest.mark.parametrize(
        "outcome", [{}, {**_PAIR, "false_statement": " "}, {**_PAIR, "true_statement": 1}, "x"]
    )
    def test_項目が欠けるか空なら対を返さない(self, outcome: Any) -> None:
        assert _model(_FakeBedrock(outcome)).write_pair("教材") is None

    def test_正しい文と誤りの文が同じなら対を返さない(self) -> None:
        same = {**_PAIR, "false_statement": _PAIR["true_statement"]}
        assert _model(_FakeBedrock(same)).write_pair("教材") is None


class TestAnswer:
    @pytest.mark.parametrize("answer", ["yes", "no"])
    def test_教材と文を渡して答えを受け取る(self, answer: str) -> None:
        client = _FakeBedrock({"answer": answer})
        assert _model(client).answer_from_material("問題の文", "教材の本文") == answer
        assert "問題の文" in client.sent
        assert "教材の本文" in client.sent

    @pytest.mark.parametrize("outcome", [{"answer": "unknown"}, {"answer": "はい"}, {}])
    def test_教材から決まらないか形式が違えば答えなしとする(self, outcome: Any) -> None:
        assert _model(_FakeBedrock(outcome)).answer_from_material("文", "教材") is None

    def test_教材なしの答えは文だけを渡しはいかいいえで聞く(self) -> None:
        client = _FakeBedrock({"answer": "no"})
        assert _model(client).answer_from_knowledge("問題の文") == "no"
        spec = client.calls[0]["toolConfig"]["tools"][0]["toolSpec"]
        assert spec["inputSchema"]["json"]["properties"]["answer"]["enum"] == ["yes", "no"]


@pytest.mark.parametrize(
    "error",
    [
        ClientError({"Error": {"Code": "AccessDeniedException", "Message": "x"}}, "Converse"),
        UnauthorizedSSOTokenError(),
    ],
)
def test_Bedrockを呼べなければ問題の不出来として扱わず止める(error: Exception) -> None:
    with pytest.raises(QuizAuthoringError, match="Bedrock"):
        _model(_FakeBedrock(error)).write_pair("教材")
