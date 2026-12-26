"""LLM_PROVIDER ごとの、チャット応答のモデルと質問の埋め込みの組み立て

チャット応答と埋め込みは同じ提供元の API キー 1 つで動かす。Gemini は、講座の演習で
受講生が Google AI Studio の無料枠のキーだけで demo-api を動かせるようにするためのもの。
"""

from typing import Protocol

import boto3
from botocore.config import Config
from google import genai
from pydantic_ai.models import Model
from pydantic_ai.models.bedrock import BedrockConverseModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.providers.bedrock import BedrockProvider
from pydantic_ai.providers.google import GoogleProvider
from quri_chat_core.domain.model_policy import ModelPolicy
from quri_chat_core.infrastructure.agent_factory import create_openai_model
from quri_chat_core.infrastructure.config import OpenAICredentials, build_async_openai_client

from src.config import AgentSettings
from src.infrastructure.embeddings import BedrockEmbedder, Embedder, GeminiEmbedder, OpenAIEmbedder


class LlmProvider(Protocol):
    """チャット応答のモデルと質問の埋め込みを、同じ提供元から作る"""

    strip_thinking_tags: bool
    """モデルが本文の中に <thinking> などの思考のタグを混ぜるか。True ならエンジンに取り除かせる"""

    def create_chat_model(self, model_name: str) -> Model:
        """ANSWER_AGENT_MODEL_NAME のモデルを作る"""
        ...

    def create_embedder(self) -> Embedder:
        """検索と索引づくりに使う埋め込みを作る"""
        ...


class OpenAILlmProvider:
    """OpenAI API で応答と埋め込みを作る"""

    strip_thinking_tags = False

    def __init__(self, api_key: str):
        self._creds = OpenAICredentials(api_key=api_key)

    def create_chat_model(self, model_name: str) -> Model:
        return create_openai_model(ModelPolicy(answer_agent_model_name=model_name), self._creds)

    def create_embedder(self) -> Embedder:
        return OpenAIEmbedder(client=build_async_openai_client(self._creds))


class GeminiLlmProvider:
    """Gemini API（Google AI Studio のキー）で応答と埋め込みを作る"""

    strip_thinking_tags = False

    def __init__(self, client: genai.Client):
        self._client = client

    def create_chat_model(self, model_name: str) -> Model:
        return GoogleModel(model_name, provider=GoogleProvider(client=self._client))

    def create_embedder(self) -> Embedder:
        return GeminiEmbedder(self._client)


class BedrockLlmProvider:
    """Amazon Bedrock（Nova など）で応答と埋め込みを作る。認証は AWS の標準の認証情報を使う"""

    # Nova は、ツールを使う応答で本文の中に <thinking> と <answer> のタグを混ぜて返す
    strip_thinking_tags = True

    def __init__(self, region_name: str):
        self._region_name = region_name

    def create_chat_model(self, model_name: str) -> Model:
        return BedrockConverseModel(
            model_name, provider=BedrockProvider(region_name=self._region_name)
        )

    def create_embedder(self) -> Embedder:
        # 索引の作成は数千件を続けて呼び、既定の再試行（3 回）では上限に当たって失敗する。adaptive は上限に合わせて呼び出しを遅くする
        retry_config = Config(retries={"mode": "adaptive", "total_max_attempts": 10})
        return BedrockEmbedder(
            boto3.client("bedrock-runtime", region_name=self._region_name, config=retry_config)
        )


def create_llm_provider(settings: AgentSettings) -> LlmProvider:
    """LLM_PROVIDER に応じた LlmProvider を作る。

    Raises:
        RuntimeError: LLM_PROVIDER に対応する API キーが未設定の場合
    """
    api_key = settings.require_api_key()
    match settings.llm_provider:
        case "openai":
            return OpenAILlmProvider(api_key)
        case "gemini":
            return GeminiLlmProvider(genai.Client(api_key=api_key))
        case "bedrock":
            return BedrockLlmProvider(settings.aws_region)
