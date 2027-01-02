"""カタログ系エンドポイントのテスト"""

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from src.config import AgentSettings
from src.infrastructure.question_files import load_question_sets
from src.main import create_app
from src.quiz_authoring.files import create_document
from tests.conftest import FakeChatEngine
from tests.quiz_authoring.factories import question, question_set


class TestGetUsersCourses:
    """GET /v1/users/me/courses"""

    async def test_受講中コース一覧が返る(self, client: AsyncClient) -> None:
        response = await client.get("/v1/users/me/courses")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 2  # ml-basics, stats
        slugs = {c["slug"] for c in data}
        assert "ml-basics" in slugs
        assert "stats" in slugs

    async def test_コースに講義リストが含まれる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/users/me/courses")
        data = response.json()
        ml = next(c for c in data if c["slug"] == "ml-basics")
        assert "lectures" in ml
        lecture_slugs = {lec["slug"] for lec in ml["lectures"]}
        assert "nn" in lecture_slugs
        assert "cv" in lecture_slugs


class TestGetCourse:
    """GET /v1/courses/{course_slug}"""

    async def test_存在するコースが返る(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics")
        assert response.status_code == 200
        data = response.json()
        assert data["slug"] == "ml-basics"
        assert data["title"] == "機械学習入門"

    async def test_存在しないコースは404になる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/nonexistent")
        assert response.status_code == 404


class TestListLectures:
    """GET /v1/courses/{course_slug}/lectures"""

    async def test_講義一覧が返る(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics/lectures")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        slugs = {lec["slug"] for lec in data}
        assert "nn" in slugs
        assert "cv" in slugs

    async def test_存在しないコースは404になる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/nonexistent/lectures")
        assert response.status_code == 404


class TestGetLecture:
    """GET /v1/courses/{course_slug}/lectures/{lecture_slug}"""

    async def test_講義詳細が返る(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics/lectures/nn")
        assert response.status_code == 200
        data = response.json()
        assert data["slug"] == "nn"
        assert data["title"] == "ニューラルネットワーク"

    async def test_存在しない講義は404になる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics/lectures/nonexistent")
        assert response.status_code == 404


class TestListCourseMaterials:
    """GET /v1/courses/{course_slug}/materials"""

    async def test_コースの教材一覧が返る(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics/materials")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) >= 1

    async def test_存在しないコースは404になる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/nonexistent/materials")
        assert response.status_code == 404


class TestListLectureMaterials:
    """GET /v1/courses/{course_slug}/lectures/{lecture_slug}/materials"""

    async def test_講義の教材一覧が返る(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics/lectures/nn/materials")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) >= 1
        for item in data:
            assert "id" in item
            assert "title" in item
            assert item["revision_date_display_enabled"] is False

    async def test_存在しない講義は404になる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/courses/ml-basics/lectures/nonexistent/materials")
        assert response.status_code == 404

    async def test_ノートブック教材一覧にgoogle_drive_file_idが含まれる(
        self, client: AsyncClient
    ) -> None:
        # manifest で NN 講義ノートに google_drive_file_id を付与済み
        response = await client.get("/v1/courses/ml-basics/lectures/nn/materials")
        assert response.status_code == 200
        nn = next(m for m in response.json() if m["title"] == "NN 講義ノート")
        assert nn["google_drive_file_id"] == "1ud1Qqea58a_dstGbiPvdOSFh90n2x0IU"

    async def test_google_drive_file_idを持たない教材はnullで返る(
        self, client: AsyncClient
    ) -> None:
        response = await client.get("/v1/courses/ml-basics/lectures/cv/materials")
        assert response.status_code == 200
        cnn = next(m for m in response.json() if m["title"] == "CNN 講義ノート")
        assert cnn["google_drive_file_id"] is None


class TestGetMaterial:
    """GET /v1/materials/{material_id}"""

    async def test_存在する教材が返る(self, client: AsyncClient) -> None:
        # まず教材一覧から ID を取得する
        list_response = await client.get("/v1/courses/ml-basics/lectures/nn/materials")
        materials = list_response.json()
        assert len(materials) >= 1
        material_id = materials[0]["id"]

        response = await client.get(f"/v1/materials/{material_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == material_id
        assert "content_url" in data
        assert "http://testserver/static/materials/" in data["content_url"]
        assert data["revision_date_display_enabled"] is False

    async def test_教材詳細にgoogle_drive_file_idとfile_typeが含まれる(
        self, client: AsyncClient
    ) -> None:
        # NN 講義ノート（google_drive_file_id 付き）の ID を一覧から取得する
        list_response = await client.get("/v1/courses/ml-basics/lectures/nn/materials")
        nn = next(m for m in list_response.json() if m["title"] == "NN 講義ノート")

        response = await client.get(f"/v1/materials/{nn['id']}")
        assert response.status_code == 200
        data = response.json()
        assert data["google_drive_file_id"] == "1ud1Qqea58a_dstGbiPvdOSFh90n2x0IU"
        # #16 で MaterialDetail に追加された file_type も file_name から導出して返す
        assert data["file_type"] == "txt"

    async def test_存在しない教材は404になる(self, client: AsyncClient) -> None:
        response = await client.get("/v1/materials/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404


class TestQuizAvailability:
    """理解度チェックを受けられるかは、講義ごとの問題の有無から決まる"""

    @pytest.fixture
    def agent_settings(self, agent_settings: AgentSettings) -> AgentSettings:
        """nn は受けられ、cv はどのトピックも 3 問しかなく受けられない"""
        directory = Path(agent_settings.quiz_questions_dir)
        for lecture_slug, count in (("nn", 4), ("cv", 3)):
            questions = [
                question(first + i, slug, "yes" if i < 2 else "no")
                for first, slug in ((1, "a"), (11, "b"), (21, "c"))
                for i in range(count)
            ]
            create_document(
                directory / f"{lecture_slug}.json",
                question_set(*questions, course_slug="ml-basics", lecture_slug=lecture_slug),
            )
        return agent_settings

    async def test_問題がそろった講義だけ受けられる(self, client: AsyncClient) -> None:
        nn = await client.get("/v1/courses/ml-basics/lectures/nn")
        cv = await client.get("/v1/courses/ml-basics/lectures/cv")
        assert nn.json()["is_quiz_available"] is True
        assert cv.json()["is_quiz_available"] is False

    @pytest.mark.parametrize("path", ["/v1/users/me/courses", "/v1/courses/ml-basics/lectures"])
    async def test_講義の一覧でも受けられる講義が分かる(
        self, client: AsyncClient, path: str
    ) -> None:
        data = (await client.get(path)).json()
        lectures = data[0]["lectures"] if path.endswith("courses") else data
        assert {lec["slug"]: lec["is_quiz_available"] for lec in lectures} == {
            "nn": True,
            "cv": False,
        }

    async def test_受けられる講義が1つもないコースだけ無効になる(self, client: AsyncClient) -> None:
        ml_basics = await client.get("/v1/courses/ml-basics")
        stats = await client.get("/v1/courses/stats")
        assert ml_basics.json()["quiz_disabled"] is False
        assert stats.json()["quiz_disabled"] is True

    async def test_索引にない講義の問題だけではコースは有効にならない(
        self, agent_settings: AgentSettings
    ) -> None:
        directory = Path(agent_settings.quiz_questions_dir)
        written = load_question_sets(directory)["ml-basics", "nn"]
        misplaced = written.model_copy(update={"course_slug": "stats", "lecture_slug": "typo"})
        create_document(directory / "typo.json", misplaced)
        app = create_app(agent_settings, chat_engine=FakeChatEngine())
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            stats = await client.get("/v1/courses/stats")
        assert stats.json()["quiz_disabled"] is True
