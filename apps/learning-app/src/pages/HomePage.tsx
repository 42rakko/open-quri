import { useState } from 'react'
import { useViewTransitionNavigate as useNavigate } from '@/lib/useViewTransitionNavigate'
import { HomeScreen } from '@/components/screen/home/home-screen'
import type { CourseSchedule, PromptSuggestion } from '@/components/screen/home/home-screen'
import {
  LecturePickerDialog,
  type LecturePicker,
  type LecturePickerLecture,
} from '@/components/screen/home/lecture-picker-dialog'
import { useApi } from '@/lib/api-context'
import { useChatStream } from '@/features/chat'
import { useRecommendedQuestions } from '@/features/recommendations'
import { useTranslation } from '@/i18n/messages'
import { trackEvent } from '@/lib/analytics'
import { isCourseClosed } from '@/lib/course-closure'
import type { components } from '@quri/contracts/types'

type LectureListItem = components['schemas']['LectureListItem']

export default function HomePage() {
  const t = useTranslation()
  const navigate = useNavigate()
  const $api = useApi()
  const { sendMessage } = useChatStream()
  const { questions: recommendedQuestions } = useRecommendedQuestions()

  const [picker, setPicker] = useState<LecturePicker | null>(null)

  // WebShell が既にフェッチ済みなので TanStack Query のキャッシュから取得（追加リクエストなし）
  const { data: coursesData } = $api.useSuspenseQuery('get', '/v1/users/me/courses')

  // 開いたままの画面でも closes_at を過ぎたら終了扱いにするため、メモ化せず描画のたびに現在時刻で計算する
  const now = new Date()
  const courseSchedules: CourseSchedule[] = (coursesData ?? []).map((course) => {
    const scheduled = course.lectures
      .filter((l) => l.scheduled_at != null)
      .map((l) => ({ ...l, scheduledAt: new Date(l.scheduled_at!) }))
      .sort((a, b) => a.scheduledAt.getTime() - b.scheduledAt.getTime())

    // 一番近い過去の講義（now以前で最も新しいもの）
    const pastLectures = scheduled.filter((l) => l.scheduledAt.getTime() <= now.getTime())
    const past = pastLectures.length > 0 ? pastLectures[pastLectures.length - 1] : undefined

    // 一番近い未来の講義（nowより後で最も古いもの）
    const next = scheduled.find((l) => l.scheduledAt.getTime() > now.getTime())

    return {
      courseSlug: course.slug,
      courseTitle: course.title,
      courseTitleLocale: course.title_locale,
      totalLectures: course.lectures.length,
      closed: isCourseClosed(course.closes_at, now),
      pastLecture: past
        ? {
            slug: past.slug,
            title: past.title,
            titleLocale: past.title_locale,
            scheduledAt: past.scheduled_at!,
          }
        : undefined,
      nextLecture: next
        ? {
            slug: next.slug,
            title: next.title,
            titleLocale: next.title_locale,
            scheduledAt: next.scheduled_at!,
          }
        : undefined,
    }
  })

  const handleSubmit = (text: string) => {
    const requestToken = sendMessage(text)
    // chat_message_send: ホームからの送信は常に新規スレッド・スコープなし
    trackEvent('chat_message_send', {
      screen_name: 'home',
      thread_kind: 'new',
      thread_correlation_id: requestToken,
      scope_type: 'none',
      attached_material_count: 0,
      message_length: text.length,
    })
    navigate(`/chat/${requestToken}`)
  }

  const handleLectureClick = (courseSlug: string, lectureSlug: string) => {
    navigate(`/courses/${courseSlug}/lectures/${lectureSlug}`)
  }

  const sendAboutLecture = (text: string, courseSlug: string, lecture: LecturePickerLecture) => {
    const requestToken = sendMessage(text, {
      scope: { type: 'lecture', courseSlug, lectureSlug: lecture.slug, label: lecture.title },
    })
    trackEvent('chat_message_send', {
      screen_name: 'home',
      thread_kind: 'new',
      thread_correlation_id: requestToken,
      scope_type: 'lecture',
      course_slug: courseSlug,
      lecture_slug: lecture.slug,
      attached_material_count: 0,
      message_length: text.length,
    })
    navigate(`/chat/${requestToken}`)
  }

  /** 受講中のコースから、条件に合う講義だけを選択肢にする。選べる講義がないコースは出さない */
  const pickerCourses = (isSelectable: (lecture: LectureListItem) => boolean) =>
    (coursesData ?? [])
      .filter((course) => !isCourseClosed(course.closes_at, now))
      .map((course) => ({
        slug: course.slug,
        title: course.title,
        titleLocale: course.title_locale,
        lectures: course.lectures
          .filter(isSelectable)
          .map((l) => ({ slug: l.slug, title: l.title, titleLocale: l.title_locale })),
      }))
      .filter((course) => course.lectures.length > 0)

  // 提案の文だけではどの講義のことか伝わらないので、先に講義を選んでもらう
  const askAboutLecture = (text: string, prompt: string) => ({
    text,
    picker: {
      title: t('home_pick_lecture_to_ask_title'),
      courses: pickerCourses(() => true),
      onSelect: (courseSlug: string, lecture: LecturePickerLecture) =>
        sendAboutLecture(prompt, courseSlug, lecture),
    },
  })
  const lectureSuggestions: PromptSuggestion[] = [
    askAboutLecture(t('home_suggest_summarize'), t('home_suggest_summarize')),
    // ボタンの短い文のままだと、教材を使わず一般的な用語を選んで答えることがある
    askAboutLecture(t('home_suggest_explain_terms'), t('home_suggest_explain_terms_prompt')),
    {
      text: t('home_suggest_check_understanding'),
      picker: {
        title: t('home_pick_lecture_to_check_title'),
        courses: pickerCourses((l) => l.is_quiz_available === true),
        onSelect: (courseSlug: string, lecture: LecturePickerLecture) =>
          handleLectureClick(courseSlug, lecture.slug),
      },
    },
  ]
    .filter((suggestion) => suggestion.picker.courses.length > 0)
    .map((suggestion) => ({
      text: suggestion.text,
      onClick: () => setPicker(suggestion.picker),
    }))

  const promptSuggestions =
    recommendedQuestions.length > 0
      ? recommendedQuestions.map((text) => ({ text, onClick: () => handleSubmit(text) }))
      : lectureSuggestions

  return (
    <>
      <HomeScreen
        greeting={t('home_greeting')}
        promptSuggestions={promptSuggestions}
        courseSchedules={courseSchedules}
        onSubmit={handleSubmit}
        onLectureClick={handleLectureClick}
        onCourseClick={(courseSlug) => navigate(`/courses/${courseSlug}`)}
      />
      <LecturePickerDialog picker={picker} onClose={() => setPicker(null)} />
    </>
  )
}
