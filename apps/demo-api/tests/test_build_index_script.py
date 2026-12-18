"""索引ビルド CLI（scripts/build_index.py）のテスト"""

from pathlib import Path

import pytest

from scripts.build_index import main


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """開発者の .env や環境変数のキーを読まないようにする"""
    monkeypatch.chdir(tmp_path)
    for name in ("LLM_PROVIDER", "OPENAI_API_KEY", "GEMINI_API_KEY", "AWS_PROFILE"):
        monkeypatch.delenv(name, raising=False)


class TestBuildIndexScript:
    def test_Bedrockで存在しないAWS_PROFILEならログイン方法を示して失敗する(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        materials_dir: Path,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setenv("LLM_PROVIDER", "bedrock")
        monkeypatch.setenv("AWS_PROFILE", "no-such-profile")
        output = tmp_path / "index.sqlite"

        exit_code = main(["--materials-dir", str(materials_dir), "--output", str(output)])

        assert exit_code == 1
        err = capsys.readouterr().err
        assert "no-such-profile" in err
        assert "aws sso login" in err
        assert not output.exists()

    def test_GeminiでGEMINI_API_KEYが未設定なら設定方法を示して失敗する(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        materials_dir: Path,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setenv("LLM_PROVIDER", "gemini")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-not-used")
        output = tmp_path / "index.sqlite"

        exit_code = main(["--materials-dir", str(materials_dir), "--output", str(output)])

        assert exit_code == 1
        assert "GEMINI_API_KEY" in capsys.readouterr().err
        assert not output.exists()

    def test_LLM_PROVIDERを指定しなければOPENAI_API_KEYを求める(
        self, capsys: pytest.CaptureFixture[str], materials_dir: Path, tmp_path: Path
    ) -> None:
        exit_code = main(
            ["--materials-dir", str(materials_dir), "--output", str(tmp_path / "index.sqlite")]
        )

        assert exit_code == 1
        assert "OPENAI_API_KEY" in capsys.readouterr().err
