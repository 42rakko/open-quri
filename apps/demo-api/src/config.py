"""AgentSettings - アプリケーション設定"""

from typing import Literal

import boto3
from botocore.exceptions import ProfileNotFound
from pydantic_settings import BaseSettings

# チャット応答と質問の埋め込みに使う API の提供元。索引を作るときにも同じ値を使う
LlmProviderName = Literal["openai", "gemini", "bedrock"]


class AgentSettings(BaseSettings):
    """アプリケーション設定"""

    llm_provider: LlmProviderName = "openai"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    # bedrock のときだけ使う。既定値は講座の AWS 環境（Bedrock）のリージョンにそろえる
    aws_region: str = "us-east-1"
    answer_agent_model_name: str = ""
    index_db_path: str = "data/index.sqlite"
    chat_db_path: str = "data/chat.sqlite"
    # 理解度チェックの出題用の問題。確認していない候補や検証用の問題がある親ディレクトリは指定しない
    quiz_questions_dir: str = "data/quiz/questions"
    quiz_db_path: str = "data/quiz.sqlite"
    materials_dir: str = "data/materials"
    public_base_url: str = "http://localhost:8001"
    cors_origins: str = "http://localhost:5173"
    # 1 にすると、質問ごとに回答までの流れをターミナルと quri_trace_file（JSONL）に書き出す
    quri_trace: bool = False
    quri_trace_file: str = "data/traces.jsonl"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    def require_api_key(self) -> str:
        """LLM_PROVIDER に対応する API キーを返す。bedrock は API キーを使わないので空文字を返す。

        Raises:
            RuntimeError: そのキーが未設定の場合、または bedrock で AWS_PROFILE のプロファイルが
                見つからない場合（設定方法を案内する）
        """
        match self.llm_provider:
            case "openai":
                api_key, env_name, placeholder = self.openai_api_key, "OPENAI_API_KEY", "openai"
            case "gemini":
                api_key, env_name, placeholder = self.gemini_api_key, "GEMINI_API_KEY", "gemini"
            case "bedrock":
                _require_aws_profile()
                return ""
        if not api_key:
            raise RuntimeError(
                f"{env_name} が設定されていません（LLM_PROVIDER={self.llm_provider}）。\n"
                ".env ファイルに以下を設定してください:\n"
                f"  {env_name}=<your-{placeholder}-api-key>"
            )
        return api_key


def _require_aws_profile() -> None:
    """AWS_PROFILE のプロファイルが読めることを確かめる。

    boto3 はクライアントを作る時点でプロファイルを読み、見つからなければ ProfileNotFound を
    投げる。起動前の検査（pnpm dev）と索引ビルドで、素のトレースバックではなく対処を示すため、
    ここで先に確かめる。SSO のトークン切れは、実際に呼び出すまで分からないので扱わない。
    """
    try:
        boto3.Session()
    except ProfileNotFound as e:
        raise RuntimeError(
            f"AWS のプロファイル {e.kwargs['profile']} が見つかりません（LLM_PROVIDER=bedrock）。\n"
            "AWS_PROFILE に ~/.aws/config にあるプロファイル名を設定し、ログインしてください:\n"
            "  aws sso login --profile <プロファイル名>"
        ) from e
