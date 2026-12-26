"""LLM_PROVIDER ごとのチャットモデルと埋め込みの組み立てのテスト"""

from typing import Any

import boto3
import pytest
from pydantic_ai.models.bedrock import BedrockConverseModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIResponsesModel

from src.config import AgentSettings
from src.infrastructure.embeddings import BedrockEmbedder, GeminiEmbedder, OpenAIEmbedder
from src.infrastructure.llm_provider import BedrockLlmProvider, create_llm_provider


class TestCreateLlmProvider:
    def test_OpenAIではOpenAIのチャットモデルと埋め込みを使う(self) -> None:
        provider = create_llm_provider(
            AgentSettings(llm_provider="openai", openai_api_key="sk-fake")
        )

        model = provider.create_chat_model("gpt-5.4")

        assert isinstance(model, OpenAIResponsesModel)
        assert model.model_name == "gpt-5.4"
        assert isinstance(provider.create_embedder(), OpenAIEmbedder)

    def test_GeminiではGeminiのチャットモデルと埋め込みを使う(self) -> None:
        provider = create_llm_provider(
            AgentSettings(llm_provider="gemini", gemini_api_key="gemini-fake")
        )

        model = provider.create_chat_model("gemini-3.5-flash-lite")

        assert isinstance(model, GoogleModel)
        assert model.model_name == "gemini-3.5-flash-lite"
        assert isinstance(provider.create_embedder(), GeminiEmbedder)

    def test_BedrockはAPIキーなしでBedrockのチャットモデルと埋め込みを使う(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # boto3 はクライアントを作る時点でプロファイルを読むので、開発者の ~/.aws から切り離す
        monkeypatch.delenv("AWS_PROFILE", raising=False)
        monkeypatch.delenv("AWS_DEFAULT_PROFILE", raising=False)
        monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")
        monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
        provider = create_llm_provider(
            AgentSettings(llm_provider="bedrock", aws_region="us-east-1")
        )

        model = provider.create_chat_model("us.amazon.nova-lite-v1:0")

        assert isinstance(model, BedrockConverseModel)
        assert model.model_name == "us.amazon.nova-lite-v1:0"
        assert isinstance(provider.create_embedder(), BedrockEmbedder)

    def test_Bedrockの埋め込みはスロットリングに合わせて呼び出しを遅くし10回まで試す(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("AWS_PROFILE", raising=False)
        monkeypatch.delenv("AWS_DEFAULT_PROFILE", raising=False)
        monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")
        created: list[Any] = []
        real_client = boto3.client

        def recording_client(*args: Any, **kwargs: Any) -> Any:
            created.append(real_client(*args, **kwargs))
            return created[-1]

        monkeypatch.setattr("src.infrastructure.llm_provider.boto3.client", recording_client)

        BedrockLlmProvider("us-east-1").create_embedder()

        assert created[0].meta.config.retries == {"mode": "adaptive", "total_max_attempts": 10}

    @pytest.mark.parametrize(
        ("settings", "expected"),
        [
            (AgentSettings(llm_provider="openai", openai_api_key="sk-fake"), False),
            (AgentSettings(llm_provider="gemini", gemini_api_key="gemini-fake"), False),
            # Nova は本文の中に <thinking> と <answer> のタグを混ぜて返す
            (AgentSettings(llm_provider="bedrock", aws_region="us-east-1"), True),
        ],
        ids=["openai", "gemini", "bedrock"],
    )
    def test_本文から思考のタグを取り除く必要があるのはBedrockだけ(
        self, monkeypatch: pytest.MonkeyPatch, settings: AgentSettings, expected: bool
    ) -> None:
        monkeypatch.delenv("AWS_PROFILE", raising=False)
        monkeypatch.delenv("AWS_DEFAULT_PROFILE", raising=False)
        monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")

        assert create_llm_provider(settings).strip_thinking_tags is expected
