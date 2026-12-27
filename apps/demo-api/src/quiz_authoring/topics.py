"""講義のトピックの定義

索引にはトピックがないので、人が講義ごとに 3 つを決め、教材のページ範囲で表す。
"""

from collections.abc import Iterator
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from src.quiz_authoring.files import Document

_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]
# 4 つ以上にすると 1 トピックあたりの問題が足りず、理解度を推定できない
_TOPICS_PER_LECTURE = 3


class PageRange(Document):
    """first ページから last ページまで（last を含む）"""

    first: Annotated[int, Field(ge=1)]
    last: int

    @model_validator(mode="after")
    def _reject_reversed(self) -> Self:
        if self.last < self.first:
            raise ValueError(f"last が first より前です: {self.first}〜{self.last}")
        return self


class TopicPages(Document):
    """1 つの教材の中で、トピックを扱うページ"""

    material_id: UUID
    ranges: Annotated[tuple[PageRange, ...], Field(min_length=1)]


class TopicPlan(Document):
    slug: _Slug
    name: _Text
    pages: Annotated[tuple[TopicPages, ...], Field(min_length=1)]

    def iter_pages(self) -> Iterator[tuple[UUID, int]]:
        """教材の ID とページ番号の組"""
        for pages in self.pages:
            for page_range in pages.ranges:
                for page in range(page_range.first, page_range.last + 1):
                    yield pages.material_id, page


class LectureTopics(Document):
    """1 つの講義のトピック

    has_validation_set が True の講義では、推定の検証に使う問題を出題用と別に作る。
    """

    course_slug: _Slug
    lecture_slug: _Slug
    has_validation_set: bool
    topics: Annotated[
        tuple[TopicPlan, ...],
        Field(min_length=_TOPICS_PER_LECTURE, max_length=_TOPICS_PER_LECTURE),
    ]

    @model_validator(mode="after")
    def _reject_overlaps(self) -> Self:
        slugs = {topic.slug for topic in self.topics}
        if len(slugs) != len(self.topics):
            raise ValueError("トピックの slug が重複しています")
        self.topic_slugs_by_page()
        return self

    def topic_slugs_by_page(self) -> dict[tuple[UUID, int], str]:
        """教材の ID とページ番号から、トピックの slug を引く表

        Raises:
            ValueError: 同じページが 2 回出てくる
        """
        slugs: dict[tuple[UUID, int], str] = {}
        for topic in self.topics:
            for material_id, page in topic.iter_pages():
                if (material_id, page) in slugs:
                    raise ValueError(f"{page} ページがトピックの範囲に 2 回入っています")
                slugs[material_id, page] = topic.slug
        return slugs
