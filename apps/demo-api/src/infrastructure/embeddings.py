"""クエリ・索引用の埋め込み生成

OpenAIEmbedder は matsuolab/quri の `infra/s3_vectors/helpers.py` の embed_text と同じモデル・
呼び出しをローカル用に切り出したもの。GeminiEmbedder は、Gemini API の無料枠だけで
demo-api を動かすためのもの。どちらもクエリ埋め込みは利用者自身の API キーで生成する。
"""

import asyncio
import json
from contextvars import ContextVar
from typing import Any, Literal, Protocol

from google import genai
from google.genai import types
from openai import AsyncOpenAI

from src.infrastructure.index_db import EmbeddingModel

OPENAI_EMBEDDING_MODEL = EmbeddingModel(name="text-embedding-3-large", dimensions=3072)
# 総当たりのコサイン類似度を Python で計算するため、既定の 3072 次元より小さい 768 次元にする
GEMINI_EMBEDDING_MODEL = EmbeddingModel(name="gemini-embedding-001", dimensions=768)
# Titan V2 は 256 / 512 / 1024 次元から選べる。日本語の教材検索の精度を優先して最大の 1024 にする
BEDROCK_EMBEDDING_MODEL = EmbeddingModel(name="amazon.titan-embed-text-v2:0", dimensions=1024)
# Titan は 1 リクエスト 1 テキストなので、索引ビルドでは同時に投げる数を絞ってスロットリングを避ける
_BEDROCK_MAX_CONCURRENCY = 8


class InputTokenCounter:
    """埋め込みの入力トークン数を、質問（リクエスト）ごとに分けて合計する

    Embedder はアプリ全体で 1 つを共有し、並んだリクエストから同時に呼ばれるので、合計は
    ContextVar に置く。エージェントは検索のツールを別のタスクで動かし、そこで ContextVar に
    set した値は元のタスクに戻らないため、begin で置いた 1 つのリストに足していく。
    """

    def __init__(self) -> None:
        self._counts: ContextVar[list[int] | None] = ContextVar(
            "embedding_input_token_counts", default=None
        )

    def begin(self) -> None:
        """この質問のトークン数を 0 から数え始める"""
        self._counts.set([])

    def add(self, tokens: int) -> None:
        """トークン数を足す。索引づくりのように、数え始めていない呼び出しでは何もしない"""
        counts = self._counts.get()
        if counts is not None:
            counts.append(tokens)

    def finish(self) -> int:
        """数え終えて、begin からの合計を返す"""
        counts = self._counts.get() or []
        self._counts.set(None)
        return sum(counts)


class Embedder(Protocol):
    """テキストを埋め込みベクトルに変換するコンポーネントの Protocol"""

    @property
    def model(self) -> EmbeddingModel:
        """生成する埋め込みの種類（索引に記録し、検索時に索引と照合する）"""
        ...

    @property
    def input_token_counter(self) -> InputTokenCounter | None:
        """入力トークン数の数え手。数えない Embedder は None（0 トークンと区別する）"""
        ...

    async def embed(self, text: str) -> list[float]:
        """1 テキストを埋め込みベクトルに変換する"""
        ...

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """複数テキストをまとめて埋め込みベクトルに変換する（索引ビルド用）"""
        ...


class OpenAIEmbedder:
    """OpenAI Embeddings API による Embedder 実装"""

    model = OPENAI_EMBEDDING_MODEL
    input_token_counter = None

    def __init__(self, client: AsyncOpenAI):
        self._client = client

    async def embed(self, text: str) -> list[float]:
        resp = await self._client.embeddings.create(input=text, model=self.model.name)
        return resp.data[0].embedding

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        resp = await self._client.embeddings.create(input=texts, model=self.model.name)
        # API は入力順を保証するが、index でソートして明示的に揃える
        return [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]


class GeminiEmbedder:
    """Gemini API（google-genai）による Embedder 実装

    Gemini の埋め込みは用途（task type）で表現が変わるため、質問は検索クエリ用、
    教材のチャンクは検索対象の文書用として埋め込む。
    """

    model = GEMINI_EMBEDDING_MODEL
    input_token_counter = None

    def __init__(self, client: genai.Client):
        self._client = client

    async def embed(self, text: str) -> list[float]:
        (vector,) = await self._embed([text], task_type="RETRIEVAL_QUERY")
        return vector

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts, task_type="RETRIEVAL_DOCUMENT")

    async def _embed(
        self, texts: list[str], *, task_type: Literal["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT"]
    ) -> list[list[float]]:
        resp = await self._client.aio.models.embed_content(
            model=self.model.name,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=self.model.dimensions,
            ),
        )
        if resp.embeddings is None:
            raise ValueError("Gemini API の応答に埋め込みが含まれていません")
        return [list(e.values or []) for e in resp.embeddings]


class BedrockEmbedder:
    """Amazon Bedrock の Titan Text Embeddings V2 による Embedder 実装

    boto3 は同期クライアントなので、スレッドに逃がしてイベントループを塞がない。
    Titan は質問と文書で表現を分けないため、embed と embed_batch で同じ呼び出しを使う。
    """

    model = BEDROCK_EMBEDDING_MODEL

    def __init__(self, client: Any):
        self._client = client
        self._semaphore = asyncio.Semaphore(_BEDROCK_MAX_CONCURRENCY)
        self.input_token_counter = InputTokenCounter()

    async def embed(self, text: str) -> list[float]:
        async with self._semaphore:
            vector, input_tokens = await asyncio.to_thread(self._invoke, text)
        self.input_token_counter.add(input_tokens)
        return vector

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        # gather は入力順に結果を返す
        return list(await asyncio.gather(*(self.embed(t) for t in texts)))

    def _invoke(self, text: str) -> tuple[list[float], int]:
        """埋め込みと、Titan が数えた入力トークン数を返す"""
        resp = self._client.invoke_model(
            modelId=self.model.name,
            body=json.dumps(
                {"inputText": text, "dimensions": self.model.dimensions, "normalize": True}
            ),
        )
        payload = json.loads(resp["body"].read())
        return payload["embedding"], payload["inputTextTokenCount"]
