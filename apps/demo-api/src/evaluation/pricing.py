"""モデルの単価と費用の計算"""

from dataclasses import dataclass


@dataclass(frozen=True)
class _Price:
    """100 万トークンあたりの米ドル"""

    input: float
    output: float


# us-east-1 のオンデマンドの単価。AWS の価格表 API（AmazonBedrock、2026-12-23 公開分）で確認した
_PRICES = {
    "us.amazon.nova-lite-v1:0": _Price(input=0.06, output=0.24),
    "us.amazon.nova-pro-v1:0": _Price(input=0.80, output=3.20),
    "amazon.titan-embed-text-v2:0": _Price(input=0.02, output=0.0),
}


def token_cost_usd(model: str, *, input_tokens: int, output_tokens: int = 0) -> float | None:
    """トークン数から費用を出す。単価の分からないモデルは None（0 円と区別する）"""
    price = _PRICES.get(model)
    if price is None:
        return None
    return (input_tokens * price.input + output_tokens * price.output) / 1_000_000
