"""BedrockEmbedder（Titan Text Embeddings V2）のテスト"""

import asyncio
import json
from typing import Any

from src.infrastructure.embeddings import BEDROCK_EMBEDDING_MODEL, BedrockEmbedder


class _FakeBody:
    def __init__(self, payload: dict[str, Any]):
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode()


class _FakeBedrockRuntime:
    """invoke_model だけを持つ boto3 クライアントの代役。入力の長さを、ベクトルの先頭とトークン数に入れて返す"""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def invoke_model(self, *, modelId: str, body: str, **_: Any) -> dict[str, Any]:
        request = json.loads(body)
        self.requests.append({"modelId": modelId, **request})
        length = len(request["inputText"])
        return {"body": _FakeBody({"embedding": [float(length)], "inputTextTokenCount": length})}


class TestBedrockEmbedder:
    async def test_次元数と正規化を指定してTitanを呼ぶ(self) -> None:
        client = _FakeBedrockRuntime()

        vector = await BedrockEmbedder(client).embed("こんにちは")

        assert vector == [5.0]
        assert client.requests == [
            {
                "modelId": BEDROCK_EMBEDDING_MODEL.name,
                "inputText": "こんにちは",
                "dimensions": BEDROCK_EMBEDDING_MODEL.dimensions,
                "normalize": True,
            }
        ]

    async def test_バッチは入力順にベクトルを返す(self) -> None:
        vectors = await BedrockEmbedder(_FakeBedrockRuntime()).embed_batch(["a", "bbb", "cc"])

        assert vectors == [[1.0], [3.0], [2.0]]


class TestBedrockEmbedderInputTokens:
    async def test_数え始めてからのTitanの入力トークン数を合計する(self) -> None:
        embedder = BedrockEmbedder(_FakeBedrockRuntime())

        embedder.input_token_counter.begin()
        await embedder.embed("abc")
        await embedder.embed_batch(["de", "f"])

        assert embedder.input_token_counter.finish() == 6

    async def test_埋め込みを1度も呼ばなければ0になる(self) -> None:
        embedder = BedrockEmbedder(_FakeBedrockRuntime())

        embedder.input_token_counter.begin()

        assert embedder.input_token_counter.finish() == 0

    async def test_数え始める前の埋め込みは合計に入れない(self) -> None:
        embedder = BedrockEmbedder(_FakeBedrockRuntime())

        await embedder.embed("索引づくりの埋め込み")
        embedder.input_token_counter.begin()
        await embedder.embed("abc")

        assert embedder.input_token_counter.finish() == 3

    async def test_並んだリクエストのトークン数が混ざらない(self) -> None:
        embedder = BedrockEmbedder(_FakeBedrockRuntime())

        async def request(*texts: str) -> int:
            embedder.input_token_counter.begin()
            for text in texts:
                # エージェントはツールを別のタスクで動かすので、同じ形で呼ぶ
                await asyncio.create_task(embedder.embed(text))
            return embedder.input_token_counter.finish()

        assert await asyncio.gather(request("a", "bb"), request("cccc", "ddddd")) == [3, 9]
