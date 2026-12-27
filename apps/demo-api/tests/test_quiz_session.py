"""受けた記録の採点と集計のテスト"""

from datetime import UTC, datetime
from uuid import uuid4

from src.application.quiz_session import QuizSession, SessionAnswer, TopicResult
from tests.quiz_authoring.factories import question, question_set


def test_正解した問題だけを数えスキップは不正解とする() -> None:
    right = SessionAnswer(question=question(1, "a", "no"), answer="no", elapsed_ms=10)
    wrong = SessionAnswer(question=question(2, "a", "no"), answer="yes", elapsed_ms=20)
    skipped = SessionAnswer(question=question(3, "c", "yes"), answer=None, elapsed_ms=30)
    topics = question_set().topics
    session = QuizSession(
        session_id=uuid4(),
        course_slug="ai",
        lecture_slug="lec-01",
        submission_id=None,
        created_at=datetime(2027, 1, 1, tzinfo=UTC),
        topics=topics,
        answers=(skipped, wrong, right),
    )

    assert [a.is_correct for a in session.answers] == [False, False, True]
    assert [a.is_skipped for a in session.answers] == [True, False, False]
    assert session.score == 1
    assert session.total_elapsed_ms == 60
    # 講義のトピックの順に並べ、1 問も出ていないトピックは入れない
    assert session.topic_results == (
        TopicResult(topic=topics[0], correct_count=1, total_count=2),
        TopicResult(topic=topics[2], correct_count=0, total_count=1),
    )
