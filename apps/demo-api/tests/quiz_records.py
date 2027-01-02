"""理解度チェックの記録を保存するテスト用の部品"""

from src.application.experience import Awards, CourseRecord


def no_awards(_record: CourseRecord) -> Awards:
    return Awards(lecture_slug="lec-01", question_ids=(), completed_lectures=())
