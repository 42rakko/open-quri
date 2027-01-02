"""経験値・レベル・講義の制覇の決まり"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from src.application.quiz_clear import clear_state
from src.application.quiz_selection import PastAnswer
from src.quiz_authoring.questions import QuestionSet, is_takable

POINTS_PER_QUESTION = 10
POINTS_PER_COMPLETION = 60
_POINTS_PER_LEVEL = 200


@dataclass(frozen=True)
class EarnedExperience:
    """1 回の提出か解き直しで得た経験値"""

    question_points: int
    completion_points: int


@dataclass(frozen=True)
class CourseRecord:
    """コースで今までに答えた問題と、獲得の記録

    answers は講義の slug ごとの、理解度チェックと解き直しの回答（古い順）。
    awarded_questions は講義の slug と問題の ID の組。
    """

    answers: Mapping[str, tuple[PastAnswer, ...]]
    awarded_questions: frozenset[tuple[str, UUID]]
    completed_lectures: frozenset[str]


@dataclass(frozen=True)
class Awards:
    """1 回の提出か解き直しで獲得したもの。question_ids は lecture_slug の講義の問題"""

    lecture_slug: str
    question_ids: tuple[UUID, ...]
    completed_lectures: tuple[str, ...]


# 保存する前のコースの記録から、獲得するものを決める。例外を出すと、回答も保存されない
AwardJudge = Callable[[CourseRecord], Awards]


@dataclass(frozen=True)
class Level:
    number: int
    points_to_next: int


def level_of(points: int) -> Level:
    gained, progress = divmod(points, _POINTS_PER_LEVEL)
    return Level(number=gained + 1, points_to_next=_POINTS_PER_LEVEL - progress)


def is_completed(question_set: QuestionSet, cleared: Collection[UUID]) -> bool:
    """出題中の問題の 8 割以上と、どのトピックも半分以上をクリアしているか"""
    questions = question_set.active_questions
    cleared_slugs = [q.topic_slug for q in questions if q.question_id in cleared]
    # 割合を小数にすると、ちょうど 8 割の判定が丸めの誤差で変わるので、整数のまま比べる
    if len(cleared_slugs) * 10 < len(questions) * 8:
        return False
    return all(
        cleared_slugs.count(topic.slug) * 2 >= sum(q.topic_slug == topic.slug for q in questions)
        for topic in question_set.topics
    )


def course_question_sets(
    question_sets: Mapping[tuple[str, str], QuestionSet], course_slug: str
) -> dict[str, QuestionSet]:
    """コースの問題を、講義の slug ごとに返す"""
    return {
        lecture: questions
        for (course, lecture), questions in question_sets.items()
        if course == course_slug
    }


def judge_awards(
    question_sets: Mapping[str, QuestionSet],
    record: CourseRecord,
    lecture_slug: str,
    answers: Sequence[PastAnswer],
) -> Awards:
    """lecture_slug の講義の問題に今答えた answers で、新しく獲得するものを決める

    question_sets はコースの講義ごとの問題。制覇は、問題を減らして条件を満たした講義も拾えるように、
    受けられる講義すべてを調べる。
    """
    now = answers[-1].answered_at
    after = {
        **record.answers,
        lecture_slug: (*record.answers.get(lecture_slug, ()), *answers),
    }

    def cleared_in(lecture: str) -> set[UUID]:
        return {
            q.question_id
            for q in question_sets[lecture].active_questions
            if clear_state(q, after.get(lecture, ()), now) == "cleared"
        }

    cleared = cleared_in(lecture_slug)
    return Awards(
        lecture_slug=lecture_slug,
        question_ids=tuple(
            a.question_id
            for a in answers
            if a.question_id in cleared
            and (lecture_slug, a.question_id) not in record.awarded_questions
        ),
        completed_lectures=tuple(
            lecture
            for lecture, question_set in question_sets.items()
            if lecture not in record.completed_lectures
            and is_takable(question_set)
            and is_completed(question_set, cleared_in(lecture))
        ),
    )
