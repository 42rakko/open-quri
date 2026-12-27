"""問題を作り、解くモデル（Bedrock）"""

from typing import Annotated, Any, Protocol, Self

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import StringConstraints, ValidationError, model_validator

from src.quiz_authoring.candidates import YesNo
from src.quiz_authoring.errors import QuizAuthoringError
from src.quiz_authoring.files import Document

_MAX_TOKENS = 800
_TOOL_NAME = "record_result"
_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# 「いいえ」の問題を直接作らせると、教材どおりの正しい文に「いいえ」と付ける誤りがあった。
# そこで、正しい文を先に作らせ、その一部を変えて誤りの文にさせる
_WRITE_PAIR = (
    "あなたは、講義の理解度チェックの問題を作る出題者です。渡された教材だけを根拠に、"
    "正しい文と誤りの文を 1 つずつ作ります。\n"
    "- まず、教材に書かれている概念・理由・使い分けを 1 つ選び、正しい文を作る。\n"
    "- 次に、正しい文の大事な一部だけを変えて、教材と矛盾する誤りの文を作る。"
    "単なる否定形ではなく、受講生が誤解しそうな内容にする。\n"
    "- どちらも、教材を見ていない人がその文だけを読んで、何の話か分かる、言い切りの 1 文にする。"
    "主語を省かず、「何の」「どういう場合の」話かを文の中に書く。\n"
    "- 「この図」「この資料」「教材によると」は使わない。教材に出てくる架空の事例や会社、"
    "図の中の数字だけを知っているかも問わない。\n"
    "- 日付、人名、ページ、演習の手順、事務連絡は問わない。\n"
    "- 解説は、答え合わせをする受講生に向けて、理由を直接書く。「教材によると」「誤りの文」"
    "「正しい文」のような、問題を作る側の言葉は使わない。\n"
    f"結果は必ず {_TOOL_NAME} ツールで返してください。"
)
_ANSWER_FROM_MATERIAL = (
    "教材だけを根拠に、文が正しければ yes、教材と矛盾すれば no、"
    "教材からは決まらなければ unknown と答えてください。"
)
_ANSWER_FROM_KNOWLEDGE = (
    "あなたの知識で、文が正しければ yes、誤りなら no と答えてください。"
    "確信がなくても、どちらかを選んでください。"
)


class StatementPair(Document):
    """1 つのブロックから作った、正しい文と、その一部を変えた誤りの文"""

    true_statement: _Text
    true_explanation: _Text
    false_statement: _Text
    false_explanation: _Text

    @model_validator(mode="after")
    def _reject_same_statements(self) -> Self:
        if self.true_statement == self.false_statement:
            raise ValueError("正しい文と誤りの文が同じです")
        return self


_PAIR_SCHEMA = {
    "true_statement": {"type": "string", "description": "教材に照らして正しい 1 文"},
    "true_explanation": {
        "type": "string",
        "description": "正しい文がなぜ正しいのかの理由を 1〜2 文で",
    },
    "false_statement": {"type": "string", "description": "正しい文の一部を変えた、誤りの 1 文"},
    "false_explanation": {
        "type": "string",
        "description": "正しくはどうなのかと、その理由を 1〜2 文で",
    },
}


class QuestionModel(Protocol):
    """問題の文を作り、解くもの。答えが読めなければ None を返す"""

    def write_pair(self, material: str) -> StatementPair | None: ...

    def answer_from_material(self, statement: str, material: str) -> YesNo | None:
        """教材だけを根拠に答える。教材から決まらない場合も None"""
        ...

    def answer_from_knowledge(self, statement: str) -> YesNo | None:
        """教材を見ずに答える"""
        ...


class BedrockQuestionModel:
    def __init__(self, client: Any, model: str):
        self._client = client
        self._model = model

    def write_pair(self, material: str) -> StatementPair | None:
        values = self._call(_WRITE_PAIR, _tagged("教材", material), _PAIR_SCHEMA)
        try:
            return StatementPair.model_validate(values, strict=True)
        except ValidationError:
            return None

    def answer_from_material(self, statement: str, material: str) -> YesNo | None:
        text = f"{_tagged('教材', material)}\n\n{_tagged('文', statement)}"
        return self._ask(_ANSWER_FROM_MATERIAL, text, ["yes", "no", "unknown"])

    def answer_from_knowledge(self, statement: str) -> YesNo | None:
        return self._ask(_ANSWER_FROM_KNOWLEDGE, _tagged("文", statement), ["yes", "no"])

    def _ask(self, system: str, text: str, choices: list[str]) -> YesNo | None:
        values = self._call(system, text, {"answer": {"type": "string", "enum": choices}})
        match values:
            case {"answer": ("yes" | "no") as answer}:
                return answer
        return None

    def _call(self, system: str, text: str, properties: dict[str, Any]) -> Any:
        """ツールの引数として返ってきた値。ツールを呼ばなければ None"""
        schema = {"type": "object", "properties": properties, "required": list(properties)}
        try:
            response = self._client.converse(
                modelId=self._model,
                system=[{"text": system}],
                messages=[{"role": "user", "content": [{"text": text}]}],
                inferenceConfig={"temperature": 0.0, "maxTokens": _MAX_TOKENS},
                toolConfig={
                    "tools": [{"toolSpec": {"name": _TOOL_NAME, "inputSchema": {"json": schema}}}],
                    "toolChoice": {"tool": {"name": _TOOL_NAME}},
                },
            )
        except (ClientError, BotoCoreError) as e:
            raise QuizAuthoringError(f"Bedrock を呼べません: {e}") from e
        for content in response["output"]["message"]["content"]:
            if "toolUse" in content:
                return content["toolUse"]["input"]
        return None


def create_bedrock_question_model(model: str, region_name: str) -> BedrockQuestionModel:
    """AWS の標準の認証情報で Bedrock を呼ぶモデルを作る。

    Raises:
        QuizAuthoringError: AWS_PROFILE のプロファイルが見つからない
    """
    # 数百回を続けて呼ぶ。adaptive は、上限に合わせて呼び出しを遅くする
    config = Config(retries={"mode": "adaptive", "total_max_attempts": 10})
    try:
        client = boto3.client("bedrock-runtime", region_name=region_name, config=config)
    except BotoCoreError as e:
        raise QuizAuthoringError(f"Bedrock を呼ぶ準備ができません: {e}") from e
    return BedrockQuestionModel(client, model)


def _tagged(name: str, text: str) -> str:
    return f"<{name}>\n{text}\n</{name}>"
