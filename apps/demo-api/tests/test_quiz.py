"""理解度チェック API のテスト"""

import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response

from src.config import AgentSettings
from src.main import create_app
from src.quiz_authoring.candidates import QuestionSource
from src.quiz_authoring.files import replace_document
from src.quiz_authoring.questions import Question, QuestionSet
from tests.conftest import FakeChatEngine
from tests.quiz_authoring.factories import question, question_set

_NN = "/v1/courses/ml-basics/lectures/nn/quiz"
# 問題のファイルがない講義。同じコースの nn は受けられる
_CV = "/v1/courses/ml-basics/lectures/cv/quiz"
# 受けられる講義が 1 つもないコース
_PROB = "/v1/courses/stats/lectures/prob/quiz"
_MISSING_LECTURE = "/v1/courses/ml-basics/lectures/missing/quiz"
_MISSING_COURSE = "/v1/courses/missing/lectures/nn/quiz"


def _nn_questions(*extra: Question) -> QuestionSet:
    """1 トピックに 4 問ずつ、「はい」と「いいえ」が半分ずつの問題"""
    questions = [
        question(first + i, slug, "yes" if i < 2 else "no")
        for first, slug in ((1, "a"), (11, "b"), (21, "c"))
        for i in range(4)
    ]
    return question_set(*questions, *extra, course_slug="ml-basics", lecture_slug="nn")


_QUESTIONS = {q.question_id: q for q in _nn_questions().questions}


@pytest.fixture
def agent_settings(agent_settings: AgentSettings) -> AgentSettings:
    """nn だけに問題を置いた設定"""
    _write_questions(agent_settings, _nn_questions())
    return agent_settings


def _nn_questions_from(block_id: str) -> QuestionSet:
    """すべての問題の根拠を block_id とする問題。教材名と本文は索引と違う"""
    source = QuestionSource(
        block_id=UUID(block_id),
        material_title="受けた時点の教材名",
        page_number=3,
        content="受けた時点の本文",
    )
    questions = _nn_questions()
    return questions.model_copy(
        update={
            "questions": tuple(q.model_copy(update={"source": source}) for q in questions.questions)
        }
    )


def _block_of(settings: AgentSettings, material_title: str) -> tuple[str, str]:
    """索引にある教材の、最初のブロックの ID と教材の ID"""
    with closing(sqlite3.connect(settings.index_db_path)) as conn:
        return conn.execute(
            "SELECT b.id, m.id FROM blocks b JOIN materials m ON m.id = b.material_id "
            "WHERE m.title = ? ORDER BY b.block_number",
            (material_title,),
        ).fetchone()


def _write_questions(settings: AgentSettings, questions: QuestionSet) -> None:
    replace_document(Path(settings.quiz_questions_dir) / "nn.json", questions)


def _write_cv_questions(settings: AgentSettings) -> None:
    """nn が受けられなくなっても、コースは無効にならないようにする"""
    questions = _nn_questions().model_copy(update={"lecture_slug": "cv"})
    replace_document(Path(settings.quiz_questions_dir) / "cv.json", questions)


async def _answers(client: AsyncClient, *, wrong: int = 0, skipped: int = 0) -> list[dict]:
    """出された 10 問への回答。先頭の wrong 問を間違え、続く skipped 問をスキップする"""
    answers = []
    for i, item in enumerate((await client.get(f"{_NN}/questions")).json()):
        correct = _QUESTIONS[UUID(item["id"])].correct_answer
        answer: str | None = correct
        if i < wrong:
            answer = "no" if correct == "yes" else "yes"
        elif i < wrong + skipped:
            answer = None
        answers.append({"question_id": item["id"], "answer": answer, "elapsed_ms": 1000 + i})
    return answers


async def _submit(
    client: AsyncClient, answers: list[dict], *, quiz: str = _NN, submission_id: str | None = None
) -> Response:
    body: dict = {"answers": answers}
    if submission_id is not None:
        body["submission_id"] = submission_id
    return await client.post(f"{quiz}/sessions", json=body)


class TestFetchQuestions:
    async def test_トピックごとに3問か4問の計10問を返す(self, client: AsyncClient) -> None:
        response = await client.get(f"{_NN}/questions")
        assert response.status_code == 200
        items = response.json()
        assert len({item["id"] for item in items}) == 10
        topics = Counter(topic["slug"] for item in items for topic in item["topics"])
        assert sorted(topics.values()) == [3, 3, 4]

    async def test_問題文とトピックを返し正解と解説と根拠は返さない(
        self, client: AsyncClient
    ) -> None:
        item = (await client.get(f"{_NN}/questions")).json()[0]
        source = _QUESTIONS[UUID(item["id"])]
        assert item == {
            "id": str(source.question_id),
            "question_text": source.statement,
            "locale": "ja",
            "question_type": "yes_no",
            "topics": [
                {
                    "slug": source.topic_slug,
                    "names": [{"locale": "ja", "name": f"{source.topic_slug} の名前"}],
                }
            ],
        }

    async def test_受けた記録に応じてまだ出していない問題を出す(self, client: AsyncClient) -> None:
        answers = await _answers(client)
        await _submit(client, answers)
        unseen = {str(i) for i in _QUESTIONS} - {a["question_id"] for a in answers}
        second = {item["id"] for item in (await client.get(f"{_NN}/questions")).json()}
        assert unseen <= second


class TestSubmitSession:
    async def test_採点した結果を返す(self, client: AsyncClient) -> None:
        answers = await _answers(client, wrong=2, skipped=1)
        response = await _submit(client, answers)
        assert response.status_code == 201
        data = response.json()
        assert data["score"] == 7
        assert data["total_questions"] == 10
        assert data["total_elapsed_ms"] == sum(range(1000, 1010))
        assert [a["is_correct"] for a in data["answers"]] == [False] * 3 + [True] * 7
        assert [a["is_skipped"] for a in data["answers"]] == [i == 2 for i in range(10)]
        assert [t["topic_slug"] for t in data["topic_scores"]] == ["a", "b", "c"]
        assert sum(t["correct_count"] for t in data["topic_scores"]) == 7
        assert sum(t["total_count"] for t in data["topic_scores"]) == 10

    async def test_回答ごとに正解と解説を返す(self, client: AsyncClient) -> None:
        answers = await _answers(client, wrong=1)
        result = (await _submit(client, answers)).json()["answers"][0]
        source = _QUESTIONS[UUID(answers[0]["question_id"])]
        assert result == {
            "question_id": str(source.question_id),
            "question_text": source.statement,
            "locale": "ja",
            "question_type": "yes_no",
            "is_skipped": False,
            "is_correct": False,
            "answer": answers[0]["answer"],
            "correct_answer": source.correct_answer,
            "elapsed_ms": 1000,
            "topics": [
                {
                    "slug": source.topic_slug,
                    "names": [{"locale": "ja", "name": f"{source.topic_slug} の名前"}],
                }
            ],
            "explanation": source.explanation,
        }

    async def test_10問でなければ422になり保存しない(self, client: AsyncClient) -> None:
        answers = await _answers(client)
        assert (await _submit(client, answers[:9])).status_code == 422
        assert (await client.get(f"{_NN}/my-sessions")).json() == []

    async def test_同じ問題が2回あれば422になる(self, client: AsyncClient) -> None:
        answers = await _answers(client)
        response = await _submit(client, [*answers[:9], answers[0]])
        assert response.status_code == 422

    async def test_その講義にない問題があれば422になる(self, client: AsyncClient) -> None:
        answers = await _answers(client)
        unknown = {"question_id": str(uuid4()), "answer": "yes", "elapsed_ms": 1}
        assert (await _submit(client, [*answers[:9], unknown])).status_code == 422

    @pytest.mark.parametrize("state", ["retired", "invalid"])
    async def test_出題中でない問題があれば422になる(
        self, state: str, agent_settings: AgentSettings
    ) -> None:
        stopped = question(99, "a", state=state)
        _write_questions(agent_settings, _nn_questions(stopped))
        async with _restarted(agent_settings) as client:
            answers = await _answers(client)
            extra = {"question_id": str(stopped.question_id), "answer": "yes", "elapsed_ms": 1}
            assert (await _submit(client, [*answers[:9], extra])).status_code == 422

    async def test_問題を無効にして受けられなくなった講義への送信は422になる(
        self, client: AsyncClient, agent_settings: AgentSettings
    ) -> None:
        answers = await _answers(client)
        shown = {a["question_id"] for a in answers}
        questions = _nn_questions().model_dump()
        # 提出する 10 問はすべて出題中のまま、残りの 1 問を無効にする
        unshown = next(q for q in questions["questions"] if str(q["question_id"]) not in shown)
        unshown["state"] = "invalid"
        _write_questions(agent_settings, QuestionSet.model_validate(questions))
        _write_cv_questions(agent_settings)
        async with _restarted(agent_settings) as restarted:
            assert (await _submit(restarted, answers)).status_code == 422
            assert (await restarted.get(f"{_NN}/my-sessions")).json() == []

    async def test_表示していた問題文が変わっていれば採点せず変わったことを伝える(
        self, client: AsyncClient, agent_settings: AgentSettings
    ) -> None:
        answers = [
            a | {"question_text": _QUESTIONS[UUID(a["question_id"])].statement}
            for a in await _answers(client)
        ]
        questions = _nn_questions().model_dump()
        for q in questions["questions"]:
            q["statement"] = f"直した {q['statement']}"
        _write_questions(agent_settings, QuestionSet.model_validate(questions))
        async with _restarted(agent_settings) as restarted:
            response = await _submit(restarted, answers)
            assert response.status_code == 422
            assert response.json()["error_code"] == "quiz_question_changed"
            assert (await restarted.get(f"{_NN}/my-sessions")).json() == []

    async def test_表示していた問題文が同じなら採点する(self, client: AsyncClient) -> None:
        answers = [
            a | {"question_text": _QUESTIONS[UUID(a["question_id"])].statement}
            for a in await _answers(client)
        ]
        assert (await _submit(client, answers)).json()["score"] == 10

    async def test_問題文が同じで正解だけを訂正したら今の正解で採点する(
        self, client: AsyncClient, agent_settings: AgentSettings
    ) -> None:
        answers = [
            a | {"question_text": _QUESTIONS[UUID(a["question_id"])].statement}
            for a in await _answers(client)
        ]
        questions = _nn_questions().model_dump()
        for q in questions["questions"]:
            q["correct_answer"] = "no" if q["correct_answer"] == "yes" else "yes"
        _write_questions(agent_settings, QuestionSet.model_validate(questions))
        async with _restarted(agent_settings) as restarted:
            response = await _submit(restarted, answers)
        assert (response.status_code, response.json()["score"]) == (201, 0)

    async def test_同じ提出を再送しても記録は1つで同じ結果を返す(
        self, client: AsyncClient, agent_settings: AgentSettings
    ) -> None:
        answers, submission_id = await _answers(client, wrong=1), str(uuid4())
        first = await _submit(client, answers, submission_id=submission_id)
        again = await _submit(client, answers, submission_id=submission_id)
        assert (again.status_code, again.json()) == (201, first.json())
        # 保存したあとで問題がなくなっても、再送には保存した結果を返す
        (Path(agent_settings.quiz_questions_dir) / "nn.json").unlink()
        async with _restarted(agent_settings) as restarted:
            after = await _submit(restarted, answers, submission_id=submission_id)
            assert (after.status_code, after.json()) == (201, first.json())
            assert (await restarted.get(f"{_NN}/summary")).json()["attempt_count"] == 1

    async def test_別の提出なら同じ回答でも別の記録になる(self, client: AsyncClient) -> None:
        answers = await _answers(client)
        for _ in range(2):
            await _submit(client, answers, submission_id=str(uuid4()))
        assert (await client.get(f"{_NN}/summary")).json()["attempt_count"] == 2

    async def test_問題のファイルがない講義への送信は422になる(self, client: AsyncClient) -> None:
        answers = await _answers(client)
        assert (await _submit(client, answers, quiz=_CV)).status_code == 422


class TestPastSessions:
    async def test_履歴を新しい順に返す(self, client: AsyncClient) -> None:
        first = (await _submit(client, await _answers(client, wrong=3))).json()
        second = (await _submit(client, await _answers(client))).json()
        items = (await client.get(f"{_NN}/my-sessions")).json()
        assert [(i["session_id"], i["score"], i["total_questions"]) for i in items] == [
            (second["session_id"], 10, 10),
            (first["session_id"], 7, 10),
        ]
        assert items[0]["created_at"] > items[1]["created_at"]

    async def test_受けていなければ履歴は空になる(self, client: AsyncClient) -> None:
        response = await client.get(f"{_NN}/my-sessions")
        assert (response.status_code, response.json()) == (200, [])

    async def test_送信したときと同じ結果をあとから返す(self, client: AsyncClient) -> None:
        submitted = (await _submit(client, await _answers(client, wrong=1, skipped=1))).json()
        response = await client.get(f"/v1/quiz/my-sessions/{submitted['session_id']}")
        assert (response.status_code, response.json()) == (200, submitted)

    async def test_ない記録は404になる(self, client: AsyncClient) -> None:
        assert (await client.get(f"/v1/quiz/my-sessions/{uuid4()}")).status_code == 404

    async def test_問題を直しても受けられなくなっても過去の結果は変わらない(
        self, client: AsyncClient, agent_settings: AgentSettings
    ) -> None:
        submitted = (await _submit(client, await _answers(client))).json()
        rewritten = _nn_questions().model_dump()
        for q in rewritten["questions"]:
            q |= {"statement": "直した問題文", "correct_answer": "yes", "topic_slug": "a"}
        _write_questions(agent_settings, QuestionSet.model_validate(rewritten))

        async with _restarted(agent_settings) as restarted:
            past = await restarted.get(f"/v1/quiz/my-sessions/{submitted['session_id']}")
            history = await restarted.get(f"{_NN}/my-sessions")
        assert past.json() == submitted
        assert [i["session_id"] for i in history.json()] == [submitted["session_id"]]


class TestCitation:
    async def test_受けた時点の記録と索引の教材から引用を作る(
        self, agent_settings: AgentSettings
    ) -> None:
        block_id, material_id = _block_of(agent_settings, "NN 講義ノート")
        _write_questions(agent_settings, _nn_questions_from(block_id))

        async with _restarted(agent_settings) as restarted:
            submitted = (await _submit(restarted, await _answers(restarted))).json()
            past = await restarted.get(f"/v1/quiz/my-sessions/{submitted['session_id']}")
        assert [a["citation"] for a in submitted["answers"]] == [
            {
                "source_type": "material",
                "media_type": "text/plain",
                "title": "受けた時点の教材名",
                "excerpt": "受けた時点の本文",
                "material_id": material_id,
                "document_type": "file",
                "page_number": 3,
            }
        ] * 10
        assert past.json() == submitted

    async def test_根拠のブロックが索引になければ引用を付けない(self, client: AsyncClient) -> None:
        submitted = (await _submit(client, await _answers(client))).json()
        assert all("citation" not in a for a in submitted["answers"])

    async def test_非公開の教材なら引用を付けない(self, agent_settings: AgentSettings) -> None:
        block_id, _ = _block_of(agent_settings, "非公開ドラフト")
        _write_questions(agent_settings, _nn_questions_from(block_id))

        async with _restarted(agent_settings) as restarted:
            submitted = (await _submit(restarted, await _answers(restarted))).json()
        assert all("citation" not in a for a in submitted["answers"])


class TestSummary:
    async def test_受けていなければ0回とnullを返す(self, client: AsyncClient) -> None:
        response = await client.get(f"{_NN}/summary")
        assert response.status_code == 200
        assert response.json() == {
            "best_score": None,
            "best_total_questions": None,
            "latest_score": None,
            "latest_total_questions": None,
            "attempt_count": 0,
            "topic_scores": [],
        }

    async def test_最高点と最新の点と最高点の回のトピック別の点を返す(
        self, client: AsyncClient
    ) -> None:
        await _submit(client, await _answers(client, wrong=5))
        best = (await _submit(client, await _answers(client, wrong=1))).json()
        await _submit(client, await _answers(client, wrong=4))
        assert (await client.get(f"{_NN}/summary")).json() == {
            "best_score": 9,
            "best_total_questions": 10,
            "latest_score": 6,
            "latest_total_questions": 10,
            "attempt_count": 3,
            "topic_scores": best["topic_scores"],
        }


class TestUnavailable:
    async def test_問題が足りない講義の取得は422になる(self, client: AsyncClient) -> None:
        assert (await client.get(f"{_CV}/questions")).status_code == 422

    async def test_受けられる講義がないコースの取得と送信は403になる(
        self, client: AsyncClient
    ) -> None:
        for response in (
            await client.get(f"{_PROB}/questions"),
            await _submit(client, [], quiz=_PROB),
        ):
            assert response.status_code == 403
            assert response.json()["error_code"] == "quiz_disabled"

    @pytest.mark.parametrize("quiz", [_MISSING_LECTURE, _MISSING_COURSE])
    async def test_存在しない講義は404になる(self, client: AsyncClient, quiz: str) -> None:
        assert (await _submit(client, [], quiz=quiz)).status_code == 404
        for path in ("questions", "my-sessions", "summary"):
            assert (await client.get(f"{quiz}/{path}")).status_code == 404


def _restarted(settings: AgentSettings) -> AsyncClient:
    """同じ設定で起動し直した demo-api のクライアント。問題のファイルは起動時に読むため"""
    app = create_app(settings, chat_engine=FakeChatEngine())
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
