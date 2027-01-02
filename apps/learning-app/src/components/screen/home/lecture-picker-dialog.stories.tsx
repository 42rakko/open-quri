import type { Meta, StoryObj } from '@storybook/react-vite'
import { LecturePickerDialog } from './lecture-picker-dialog'

const meta = {
  title: 'Screen/Home/LecturePickerDialog',
  component: LecturePickerDialog,
  parameters: { layout: 'fullscreen' },
} satisfies Meta<typeof LecturePickerDialog>

export default meta
type Story = StoryObj<typeof meta>

export const Default: Story = {
  args: {
    picker: {
      title: 'どの講義について聞きますか？',
      courses: [
        {
          slug: 'llm-2026s',
          title: 'LLM講座 2026 Spring',
          lectures: [
            { slug: 'lecture-01', title: '第1回 大規模言語モデルの基礎' },
            { slug: 'lecture-02', title: '第2回 Transformer アーキテクチャ' },
          ],
        },
        {
          slug: 'dl-2026s',
          title: '深層学習講座 2026 Spring',
          lectures: [{ slug: 'lecture-01', title: '第1回 ニューラルネットワーク入門' }],
        },
      ],
      onSelect: (courseSlug, lecture) => alert(`${courseSlug}/${lecture.slug}`),
    },
    onClose: () => alert('閉じる'),
  },
}
