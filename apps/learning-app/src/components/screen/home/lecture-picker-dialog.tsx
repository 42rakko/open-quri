import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { getContentLocaleAttributes } from '@/lib/content-locale'

export type LecturePickerLecture = {
  slug: string
  title: string
  /** API が選んだ講義タイトル翻訳の locale */
  titleLocale?: string
}

export type LecturePickerCourse = {
  slug: string
  title: string
  /** API が選んだコースタイトル翻訳の locale */
  titleLocale?: string
  lectures: LecturePickerLecture[]
}

export type LecturePicker = {
  title: string
  courses: LecturePickerCourse[]
  onSelect: (courseSlug: string, lecture: LecturePickerLecture) => void
}

export type LecturePickerDialogProps = {
  /** 表示中の一覧。null なら閉じている */
  picker: LecturePicker | null
  onClose: () => void
}

/** 提案がどの講義についてのものかを選ぶ一覧 */
export function LecturePickerDialog({ picker, onClose }: LecturePickerDialogProps) {
  return (
    <Dialog
      open={picker !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-h-[85vh] overflow-y-auto" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{picker?.title}</DialogTitle>
        </DialogHeader>
        {picker?.courses.map((course) => (
          <div key={course.slug}>
            <p
              className="mb-2 text-xs font-medium text-muted-foreground"
              {...getContentLocaleAttributes(course.titleLocale)}
            >
              {course.title}
            </p>
            <ul className="divide-y divide-border rounded-xl border border-border">
              {course.lectures.map((lecture) => (
                <li key={lecture.slug} className="group">
                  <button
                    type="button"
                    onClick={() => picker.onSelect(course.slug, lecture)}
                    className="w-full cursor-pointer px-4 py-3 text-start text-sm text-foreground transition-colors hover:bg-muted/80 group-first:rounded-t-xl group-last:rounded-b-xl"
                    {...getContentLocaleAttributes(lecture.titleLocale)}
                  >
                    {lecture.title}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </DialogContent>
    </Dialog>
  )
}
