"""LLM_PROVIDER=bedrock でのチャットの通しテスト

Amazon Nova は、本文の中に英語の思考を <thinking> で書き、本文を <answer> で囲んで返す。
create_app が、提供元の宣言（strip_thinking_tags）をチャットエンジンに渡し、受講生に流す本文と
保存する会話から、思考のタグが取り除かれることを確かめる。Bedrock の HTTP の代わりに、Nova と
同じ形の文を返す FunctionModel を使う。
"""

import json
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel

from src.config import AgentSettings
from src.infrastructure.embeddings import BEDROCK_EMBEDDING_MODEL, BedrockEmbedder, Embedder
from src.infrastructure.index_builder import build_index
from src.infrastructure.index_db import connect_index
from src.main import create_app
from tests.conftest import FakeEmbedder, parse_sse_events

_REQUEST_TOKEN = "550e8400-e29b-41d4-a716-446655440000"
_NOVA_CHUNKS = (
    "<thinking>The user asks about perceptrons.</thinking>\n",
    "<answer>\nパーセプトロンは最も単純なニューラルネットワークです。",
    "</answer><thinking>Done.</thinking>",
)


class _NovaLikeProvider:
    """Nova と同じ形の文を返す LlmProvider。Bedrock の提供元と同じく思考のタグを取り除くと宣言する"""

    strip_thinking_tags = True

    def create_chat_model(self, model_name: str) -> Model:  # noqa: ARG002 -- LlmProvider の形
        async def stream(_messages: list[ModelMessage], _info: AgentInfo) -> AsyncIterator[str]:
            for chunk in _NOVA_CHUNKS:
                yield chunk

        return FunctionModel(stream_function=stream)

    def create_embedder(self) -> Embedder:
        return FakeEmbedder(BEDROCK_EMBEDDING_MODEL)


@pytest.fixture
async def bedrock_index_conn(
    materials_dir: Path, tmp_path: Path
) -> AsyncIterator[sqlite3.Connection]:
    path = tmp_path / "bedrock-index.sqlite"
    await build_index(materials_dir, path, FakeEmbedder(BEDROCK_EMBEDDING_MODEL))
    conn = connect_index(path)
    yield conn
    conn.close()


class TestBedrockChat:
    async def test_Novaが本文に混ぜた思考のタグを受講生に流さず保存もしない(
        self,
        bedrock_index_conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("AWS_PROFILE", raising=False)
        settings = AgentSettings(
            llm_provider="bedrock",
            answer_agent_model_name="us.amazon.nova-lite-v1:0",
            chat_db_path=str(tmp_path / "chat.sqlite"),
            materials_dir=str(tmp_path / "materials"),
        )
        app = create_app(settings, index_conn=bedrock_index_conn, llm_provider=_NovaLikeProvider())

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
            response = await c.post(
                "/v1/chat",
                json={"message": "パーセプトロンとは？", "request_token": _REQUEST_TOKEN},
            )
            assert response.status_code == 200
            events = parse_sse_events(response.text)
            thread_id = next(e["data"]["threadId"] for e in events if e["type"] == "data-thread")
            thread = (await c.get(f"/v1/threads/{thread_id}")).json()

        text = "".join(e["delta"] for e in events if e.get("type") == "text-delta")
        assert text == "パーセプトロンは最も単純なニューラルネットワークです。"
        saved = [m["content"] for m in thread["messages"] if m["role"] == "assistant"]
        assert saved == ["パーセプトロンは最も単純なニューラルネットワークです。"]


class _FakeTitanBody:
    def read(self) -> bytes:
        return json.dumps(
            {"embedding": [1.0] * BEDROCK_EMBEDDING_MODEL.dimensions, "inputTextTokenCount": 7}
        ).encode()


class _FakeTitanRuntime:
    """どの入力にも 7 トークンと答える、boto3 クライアントの代役"""

    def invoke_model(self, **_kwargs: Any) -> dict[str, Any]:
        return {"body": _FakeTitanBody()}


class _VectorSearchingProvider(_NovaLikeProvider):
    """ベクトル検索を 1 回呼んでから答える LlmProvider。埋め込みは本物の BedrockEmbedder を使う"""

    def create_chat_model(self, model_name: str) -> Model:  # noqa: ARG002 -- LlmProvider の形
        async def stream(
            messages: list[ModelMessage], _info: AgentInfo
        ) -> AsyncIterator[str | DeltaToolCalls]:
            last = messages[-1]
            searched = isinstance(last, ModelRequest) and any(
                isinstance(part, ToolReturnPart) for part in last.parts
            )
            if searched:
                yield "パーセプトロンは最も単純なニューラルネットワークです。"
            else:
                yield {
                    0: DeltaToolCall(name="vector_search", json_args='{"query": "単純なモデル"}')
                }

        return FunctionModel(stream_function=stream)

    def create_embedder(self) -> Embedder:
        return BedrockEmbedder(_FakeTitanRuntime())


class TestBedrockChatTrace:
    @pytest.mark.parametrize(
        ("provider", "expected"), [(_VectorSearchingProvider(), 7), (_NovaLikeProvider(), None)]
    )
    async def test_検索の埋め込みの入力トークン数をトレースに残し数えない提供元ではnullにする(
        self,
        bedrock_index_conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        provider: _NovaLikeProvider,
        expected: int | None,
    ) -> None:
        monkeypatch.delenv("AWS_PROFILE", raising=False)
        trace_file = tmp_path / "traces.jsonl"
        settings = AgentSettings(
            llm_provider="bedrock",
            answer_agent_model_name="us.amazon.nova-lite-v1:0",
            chat_db_path=str(tmp_path / "chat.sqlite"),
            materials_dir=str(tmp_path / "materials"),
            quri_trace=True,
            quri_trace_file=str(trace_file),
        )
        app = create_app(settings, index_conn=bedrock_index_conn, llm_provider=provider)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as c:
            response = await c.post(
                "/v1/chat",
                json={"message": "パーセプトロンとは？", "request_token": _REQUEST_TOKEN},
            )

        assert response.status_code == 200
        (line,) = trace_file.read_text(encoding="utf-8").splitlines()
        assert json.loads(line)["embedding_input_tokens"] == expected
