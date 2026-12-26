"""測定の設定の誤り"""


class MeasurementSetupError(Exception):
    """demo-api の起動の仕方や、渡したファイルの誤り

    モデルの失敗ではないので、不正解として記録せず、測定を止めて直してもらう。
    """
