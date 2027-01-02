"""解き直し・経験値・進み具合の API のテスト"""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import Connection, connect
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from py_models import DisplayLocale, LectureListItem

from src.config import AgentSettings
from src.infrastructure.catalog_query_service import CatalogQueryService
from src.main import create_app
from src.quiz_authoring.candidates import QuestionSource
from src.quiz_authoring.files import replace_document
from src.quiz_authoring.questions import QuestionSet
from tests.conftest import FakeChatEngine
from tests.quiz_authoring.factories import question, question_set

_COURSE = "/v1/courses/ml-basics"
_PROGRESS = "/v1/users/me/learning-progress"


class _Clock:
    """テストから進められる時計。日本時間の 2027-01-12（火）12:00 に始まる"""

    def __init__(self) -> None:
        self.now = datetime(2027, 1, 12, 3, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, days: int) -> None:
        self.now += timedelta(days=days)


def _questions(lecture_slug: str = "nn", *, per_topic: int = 4) -> QuestionSet:
    """「はい」と「いいえ」が交互に並ぶ問題。per_topic を増やすと、後ろに足す"""
    return question_set(
        *(
            question(first + i, slug, "yes" if i % 2 == 0 else "no")
            for first, slug in ((1, "a"), (11, "b"), (21, "c"))
            for i in range(per_topic)
        ),
        course_slug="ml-basics",
        lecture_slug=lecture_slug,
    )


_QUESTIONS = {q.question_id: q for q in _questions(per_topic=5).questions}


def _write(settings: AgentSettings, questions: QuestionSet) -> None:
    replace_document(
        Path(settings.quiz_questions_dir) / f"{questions.lecture_slug}.json", questions
    )


def _edit(settings: AgentSettings, question_id: UUID, **changes: object) -> None:
    """nn の 1 問だけを直す"""
    edited = _questions()
    _write(
        settings,
        edited.model_copy(
            update={
                "questions": tuple(
                    q.model_copy(update=changes) if q.question_id == question_id else q
                    for q in edited.questions
                )
            }
        ),
    )


@pytest.fixture
def agent_settings(agent_settings: AgentSettings) -> AgentSettings:
    _write(agent_settings, _questions())
    return agent_settings


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def start(
    agent_settings: AgentSettings, clock: _Clock, index_conn: Connection
) -> Callable[[], AsyncClient]:
    """今の問題のファイルで起動する。同じ quiz.sqlite を使うので、起動し直しても記録は残る"""

    def _start() -> AsyncClient:
        app = create_app(
            agent_settings, chat_engine=FakeChatEngine(), index_conn=index_conn, clock=clock
        )
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")

    return _start


def _opposite(answer: str) -> str:
    return "no" if answer == "yes" else "yes"


async def _take(
    client: AsyncClient, *, wrong: int = 0, skipped: int = 0, lecture: str = "nn"
) -> tuple[dict, list[UUID]]:
    """理解度チェックを受け、結果と、間違えたかスキップした問題の ID を返す"""
    quiz = f"{_COURSE}/lectures/{lecture}/quiz"
    answers = []
    for i, item in enumerate((await client.get(f"{quiz}/questions")).json()):
        correct = _QUESTIONS[UUID(item["id"])].correct_answer
        answer = _opposite(correct) if i < wrong else None if i < wrong + skipped else correct
        answers.append({"question_id": item["id"], "answer": answer, "elapsed_ms": 1000})
    response = await client.post(f"{quiz}/sessions", json={"answers": answers})
    assert response.status_code == 201
    return response.json(), [UUID(a["question_id"]) for a in answers[: wrong + skipped]]


async def _review(
    client: AsyncClient, question_id: UUID, *, correct: bool = True, **overrides: object
) -> Response:
    q = _QUESTIONS[question_id]
    body: dict[str, object] = {
        "submission_id": str(uuid4()),
        "question_id": str(question_id),
        "question_text": q.statement,
        "answer": q.correct_answer if correct else _opposite(q.correct_answer),
    }
    return await client.post(f"{_COURSE}/lectures/nn/quiz/reviews", json=body | overrides)


async def _reviewable(client: AsyncClient) -> list[dict]:
    response = await client.get(f"{_COURSE}/quiz/review-questions")
    assert response.status_code == 200
    return response.json()


async def _course_progress(client: AsyncClient, course_slug: str = "ml-basics") -> dict:
    courses = (await client.get(_PROGRESS)).json()["courses"]
    return next(c for c in courses if c["course_slug"] == course_slug)


class TestReviewQuestions:
    async def test_間違えた問題とスキップした問題を翌日から正解なしで返す(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, missed = await _take(client, wrong=1, skipped=1)
            assert await _reviewable(client) == []
            clock.advance(days=1)
            items = await _reviewable(client)
        assert {UUID(item["id"]) for item in items} == set(missed)
        assert items[0] == {
            "id": items[0]["id"],
            "question_text": _QUESTIONS[UUID(items[0]["id"])].statement,
            "locale": "ja",
            "lecture_slug": "nn",
            "lecture_title": items[0]["lecture_title"],
            "reason": "missed",
        }
        assert items[0]["lecture_title"]

    async def test_講義タイトルの言語が分かれば返す(
        self, start: Callable[[], AsyncClient], clock: _Clock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # テスト用の索引はタイトルの言語を持たないので、カタログの返り値に足す
        get_lectures = CatalogQueryService.get_lectures

        async def with_locale(
            catalog: CatalogQueryService, course_slug: str
        ) -> list[LectureListItem]:
            return [
                lecture.model_copy(update={"title_locale": DisplayLocale("en")})
                for lecture in await get_lectures(catalog, course_slug) or []
            ]

        monkeypatch.setattr(CatalogQueryService, "get_lectures", with_locale)
        async with start() as client:
            await _take(client, wrong=1)
            clock.advance(days=1)
            (item,) = await _reviewable(client)
        assert (item["locale"], item["lecture_title_locale"]) == ("ja", "en")

    async def test_進み具合の数は一覧と同じになる(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            await _take(client, wrong=2)
            assert (await _course_progress(client))["review_counts"] == {"today": 0, "later": 2}
            clock.advance(days=1)
            first, _ = await _reviewable(client)
            await _review(client, UUID(first["id"]), correct=False)
            assert len(await _reviewable(client)) == 1
            assert (await _course_progress(client))["review_counts"] == {"today": 1, "later": 1}

    async def test_正解を訂正した問題はその日から見直した問題として返す(
        self, start: Callable[[], AsyncClient], agent_settings: AgentSettings
    ) -> None:
        # 訂正で「はい」と「いいえ」の数がずれて nn が受けられなくなっても、コースは無効にならない
        _write(agent_settings, _questions("cv"))
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
        _edit(agent_settings, missed, correct_answer=_opposite(_QUESTIONS[missed].correct_answer))
        async with start() as client:
            items = await _reviewable(client)
            assert [(i["id"], i["reason"]) for i in items] == [(str(missed), "revised")]
            # 訂正前に間違いとした答えが、今の正解
            result = (await _review(client, missed, correct=False)).json()
            assert result["is_correct"] is True
            assert await _reviewable(client) == []

    @pytest.mark.parametrize("state", ["retired", "invalid"])
    async def test_出題をやめた問題は数えず答えられない(
        self,
        start: Callable[[], AsyncClient],
        agent_settings: AgentSettings,
        clock: _Clock,
        state: str,
    ) -> None:
        # nn が受けられなくなっても、コースは無効にならないようにする
        _write(agent_settings, _questions("cv"))
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
        _edit(agent_settings, missed, state=state)
        clock.advance(days=1)
        async with start() as client:
            assert await _reviewable(client) == []
            assert (await _course_progress(client))["review_counts"] == {"today": 0, "later": 0}
            assert (await _review(client, missed)).status_code == 422

    async def test_受けられなくなった講義の問題も解き直せるが制覇にはならない(
        self, start: Callable[[], AsyncClient], agent_settings: AgentSettings, clock: _Clock
    ) -> None:
        _write(agent_settings, _questions("cv"))
        async with start() as client:
            # 9 問正解なので、あと 1 問で制覇の条件に届く
            _, (missed,) = await _take(client, wrong=1)
        other = next(
            q.question_id
            for q in _questions().questions
            if q.question_id != missed and q.topic_slug != _QUESTIONS[missed].topic_slug
        )
        _edit(agent_settings, other, state="invalid")
        clock.advance(days=1)
        async with start() as client:
            assert [i["id"] for i in await _reviewable(client)] == [str(missed)]
            response = await _review(client, missed)
        assert response.status_code == 201
        assert response.json()["earned_experience"] == {
            "question_points": 10,
            "completion_points": 0,
        }


class TestSubmitReview:
    async def test_正解するとクリアになり経験値を得る(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, (first, _) = await _take(client, wrong=2)
            clock.advance(days=1)
            response = await _review(client, first)
            assert response.status_code == 201
            assert response.json() == {
                "is_correct": True,
                "correct_answer": _QUESTIONS[first].correct_answer,
                "explanation": _QUESTIONS[first].explanation,
                "earned_experience": {"question_points": 10, "completion_points": 0},
            }
            assert str(first) not in {i["id"] for i in await _reviewable(client)}
            # 得点や受けた回数には影響しない
            summary = (await client.get(f"{_COURSE}/lectures/nn/quiz/summary")).json()
            assert (summary["attempt_count"], summary["best_score"]) == (1, 8)

    async def test_間違えると翌日まで解き直せない(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
            assert (await _review(client, missed)).status_code == 422
            clock.advance(days=1)
            result = (await _review(client, missed, correct=False)).json()
            assert result["is_correct"] is False
            assert result["earned_experience"] == {"question_points": 0, "completion_points": 0}
            assert (await _review(client, missed)).status_code == 422
            clock.advance(days=1)
            assert (await _review(client, missed)).json()["is_correct"] is True

    async def test_クリアした問題とまだ出していない問題は答えられない(
        self, start: Callable[[], AsyncClient]
    ) -> None:
        async with start() as client:
            result, _ = await _take(client)
            answered = {UUID(a["question_id"]) for a in result["answers"]}
            unseen = next(
                q.question_id for q in _questions().questions if q.question_id not in answered
            )
            for question_id in (next(iter(answered)), unseen):
                assert (await _review(client, question_id)).status_code == 422

    async def test_表示していた問題文が変わっていれば採点しない(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
            clock.advance(days=1)
            response = await _review(client, missed, question_text="直す前の問題文")
            assert response.status_code == 422
            assert response.json()["error_code"] == "quiz_question_changed"
            assert len(await _reviewable(client)) == 1

    async def test_同じ提出の再送には問題を直したあとでも保存した結果を返す(
        self, start: Callable[[], AsyncClient], agent_settings: AgentSettings, clock: _Clock
    ) -> None:
        submission_id = str(uuid4())
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
            clock.advance(days=1)
            first = await _review(client, missed, submission_id=submission_id)
            points = (await _course_progress(client))["experience_points"]
        _edit(
            agent_settings,
            missed,
            statement="直した問題文",
            explanation="直した解説",
            correct_answer=_opposite(_QUESTIONS[missed].correct_answer),
        )
        async with start() as client:
            again = await _review(client, missed, submission_id=submission_id)
            assert (again.status_code, again.json()) == (201, first.json())
            assert (await _course_progress(client))["experience_points"] == points

    async def test_提出の識別子がなければ受け付けない(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
            clock.advance(days=1)
            assert (await _review(client, missed, submission_id=None)).status_code == 422

    async def test_スキップは受け付けない(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
            clock.advance(days=1)
            assert (await _review(client, missed, answer=None)).status_code == 422
            assert len(await _reviewable(client)) == 1

    async def test_根拠の教材が開けるなら引用を付ける(
        self, start: Callable[[], AsyncClient], agent_settings: AgentSettings, clock: _Clock
    ) -> None:
        with closing(connect(agent_settings.index_db_path)) as conn:
            block_id, material_id = conn.execute(
                "SELECT b.id, m.id FROM blocks b JOIN materials m ON m.id = b.material_id "
                "WHERE m.title = ?",
                ("NN 講義ノート",),
            ).fetchone()
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
        source = QuestionSource(
            block_id=UUID(block_id), material_title="教材名", page_number=3, content="本文"
        )
        _edit(agent_settings, missed, source=source)
        clock.advance(days=1)
        async with start() as client:
            citation = (await _review(client, missed)).json()["citation"]
        assert citation["material_id"] == material_id
        assert (citation["title"], citation["page_number"]) == ("教材名", 3)


class TestExperience:
    async def test_初見で全問正解すれば制覇の分も得てあとから同じ値を返す(
        self, start: Callable[[], AsyncClient]
    ) -> None:
        async with start() as client:
            result, _ = await _take(client)
            assert result["earned_experience"] == {"question_points": 100, "completion_points": 60}
            # 2 回目は、まだ出していなかった 2 問の分だけ増える
            second, _ = await _take(client)
            assert second["earned_experience"] == {"question_points": 20, "completion_points": 0}
            again = await client.get(f"/v1/quiz/my-sessions/{result['session_id']}")
            assert again.json() == result
            progress = await _course_progress(client)
        assert progress == {
            "course_slug": "ml-basics",
            "level": 1,
            "experience_points": 180,
            "points_to_next_level": 20,
            "review_counts": {"today": 0, "later": 0},
        }

    async def test_9問の正解では制覇にならず解き直しで届く(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            result, (missed,) = await _take(client, wrong=1)
            assert result["earned_experience"] == {"question_points": 90, "completion_points": 0}
            clock.advance(days=1)
            earned = (await _review(client, missed)).json()["earned_experience"]
        assert earned == {"question_points": 10, "completion_points": 60}

    async def test_問題を無効にしても経験値は減らない(
        self, start: Callable[[], AsyncClient], agent_settings: AgentSettings
    ) -> None:
        _write(agent_settings, _questions("cv"))
        async with start() as client:
            result, _ = await _take(client)
        _edit(agent_settings, UUID(result["answers"][0]["question_id"]), state="invalid")
        async with start() as client:
            assert (await _course_progress(client))["experience_points"] == 160

    async def test_問題を減らして条件を満たしても次の提出まで制覇にならない(
        self, start: Callable[[], AsyncClient], agent_settings: AgentSettings
    ) -> None:
        larger = _questions(per_topic=5)
        _write(agent_settings, larger)
        async with start() as client:
            # 15 問中 10 問なので、8 割に届かない
            result, _ = await _take(client)
            assert result["earned_experience"] == {"question_points": 100, "completion_points": 0}
        # まだ出していない「はい」の問題をトピックごとに 1 問やめて、12 問中 10 問にする
        answered = {UUID(a["question_id"]) for a in result["answers"]}
        unseen_yes = {
            q.topic_slug: q.question_id
            for q in larger.questions
            if q.correct_answer == "yes" and q.question_id not in answered
        }
        assert len(unseen_yes) == 3
        _write(
            agent_settings,
            larger.model_copy(
                update={
                    "questions": tuple(
                        q.model_copy(update={"state": "retired"})
                        if q.question_id in unseen_yes.values()
                        else q
                        for q in larger.questions
                    )
                }
            ),
        )
        async with start() as client:
            assert (await _course_progress(client))["experience_points"] == 100
            second, _ = await _take(client)
        assert second["earned_experience"] == {"question_points": 20, "completion_points": 60}


class TestProgress:
    async def test_まだ何もしていなければ0とレベル1になる(
        self, start: Callable[[], AsyncClient]
    ) -> None:
        async with start() as client:
            assert (await client.get(_PROGRESS)).json()["weekly_streak"] == 0
            assert await _course_progress(client) == {
                "course_slug": "ml-basics",
                "level": 1,
                "experience_points": 0,
                "points_to_next_level": 200,
                "review_counts": {"today": 0, "later": 0},
            }

    async def test_解き直しだけの週も連続に数える(
        self, start: Callable[[], AsyncClient], clock: _Clock
    ) -> None:
        async with start() as client:
            _, (missed,) = await _take(client, wrong=1)
            clock.advance(days=7)
            await _review(client, missed)
            assert (await client.get(_PROGRESS)).json()["weekly_streak"] == 2

    async def test_理解度チェックが無効なコースは数を返さず解き直しも403になる(
        self, start: Callable[[], AsyncClient]
    ) -> None:
        async with start() as client:
            assert "review_counts" not in await _course_progress(client, "stats")
            listed = await client.get("/v1/courses/stats/quiz/review-questions")
            sent = await client.post(
                "/v1/courses/stats/lectures/prob/quiz/reviews",
                json={
                    "submission_id": str(uuid4()),
                    "question_id": str(next(iter(_QUESTIONS))),
                    "question_text": "問題文",
                    "answer": "yes",
                },
            )
        for response in (listed, sent):
            assert response.status_code == 403
            assert response.json()["error_code"] == "quiz_disabled"

    async def test_存在しないコースと講義は404になる(
        self, start: Callable[[], AsyncClient]
    ) -> None:
        body = {
            "submission_id": str(uuid4()),
            "question_id": str(next(iter(_QUESTIONS))),
            "question_text": "問題文",
            "answer": "yes",
        }
        async with start() as client:
            listed = await client.get("/v1/courses/missing/quiz/review-questions")
            sent = await client.post(f"{_COURSE}/lectures/missing/quiz/reviews", json=body)
        assert (listed.status_code, sent.status_code) == (404, 404)
