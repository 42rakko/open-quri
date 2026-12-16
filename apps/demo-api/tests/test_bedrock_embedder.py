"""BedrockEmbedder（Titan Text Embeddings V2）のテスト"""

import json
from typing import Any

from src.infrastructure.embeddings import BEDROCK_EMBEDDING_MODEL, BedrockEmbedder


class _FakeBody:
    def __init__(self, payload: dict[str, Any]):
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode()


class _FakeBedrockRuntime:
    """invoke_model だけを持つ boto3 クライアントの代役。入力の長さをベクトルの先頭に入れて返す"""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def invoke_model(self, *, modelId: str, body: str, **_: Any) -> dict[str, Any]:
        request = json.loads(body)
        self.requests.append({"modelId": modelId, **request})
        return {"body": _FakeBody({"embedding": [float(len(request["inputText"]))]})}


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
