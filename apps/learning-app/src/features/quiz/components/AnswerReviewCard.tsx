import { Check, ChevronDown, MessageCircle } from 'lucide-react'
import { Badge } from '@quri/ui/badge'
import { Button } from '@quri/ui/button'
import type { components } from '@quri/contracts/types'
import { CitationSourceCard, type CitationSourceItem } from '@/components/ui/citation-sources'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { t, useTranslation } from '@/i18n/messages'
import { useLocaleStore } from '@/stores/localeStore'
import { resolveTopicName } from '@/lib/i18n'
import { getContentLocaleAttributes } from '@/lib/content-locale'

type QuestionTopicRef = components['schemas']['QuestionTopicRef']

interface AnswerReviewCardProps {
  questionNumber: number
  questionText: string
  /** 問題文と解説で共有する翻訳 locale。省略時は本文から方向を自動判定する。 */
  contentLocale?: string
  topics: QuestionTopicRef[]
  isCorrect: boolean
  userAnswer: string | null
  correctAnswer: string
  /** `null` なら解説を描画しない。空文字は API が reject するので判定しない */
  explanation: string | null
  /** 問題の根拠にした教材の箇所。`null` なら「根拠を見る」を出さない */
  source: CitationSourceItem | null
  onOpenSource: (source: CitationSourceItem) => void
  /** この問題についてチャットで聞く質問文を渡す */
  onAsk: (question: string) => void
}

function formatAnswerLabel(answer: string): string {
  if (answer === 'yes') return t('quiz_answer_yes')
  if (answer === 'no') return t('quiz_answer_no')
  return answer
}

export default function AnswerReviewCard({
  questionNumber,
  questionText,
  contentLocale,
  topics,
  isCorrect,
  userAnswer,
  correctAnswer,
  explanation,
  source,
  onOpenSource,
  onAsk,
}: AnswerReviewCardProps) {
  const t = useTranslation()
  const locale = useLocaleStore((s) => s.locale)
  return (
    <div className="rounded-xl border border-border bg-card/80 backdrop-blur-sm">
      <div className="p-6">
        {/* Header */}
        <div className="mb-2 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium text-secondary-foreground">
              {t('quiz_answer_question_label', { number: questionNumber })}
            </span>
            {userAnswer == null ? (
              <span className="rounded-full bg-secondary px-2 py-0.5 text-xs font-medium text-muted-foreground">
                {t('quiz_result_skipped_badge')}
              </span>
            ) : isCorrect ? (
              <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700 dark:bg-green-950/50 dark:text-green-300">
                {t('quiz_result_correct_badge')}
              </span>
            ) : (
              <span className="rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
                {t('quiz_result_incorrect_badge')}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1">
            {topics.map((topic) => {
              const name = resolveTopicName(topic.names, locale, topic.slug)
              if (name === null) return null
              return (
                <Badge key={topic.slug} variant="secondary" className="text-xs">
                  {name}
                </Badge>
              )
            })}
          </div>
        </div>

        {/* Question */}
        <p
          {...getContentLocaleAttributes(contentLocale)}
          className="mb-4 text-base leading-relaxed"
        >
          {questionText}
        </p>

        {/* Answer choices — yes_no タイプ固定。他タイプ対応時に拡張 */}
        <div className="grid grid-cols-2 gap-2" role="list">
          {(['yes', 'no'] as const).map((choice) => {
            const isUserChoice = choice === userAnswer
            const isCorrectChoice = choice === correctAnswer
            const isWrongChoice = isUserChoice && !isCorrect

            let style = ''
            let icon: React.ReactNode = null
            const label = formatAnswerLabel(choice)
            let ariaLabel = label

            if (isUserChoice && isCorrect) {
              ariaLabel = t('quiz_result_user_correct_aria', { answer: label })
              style =
                'border-green-700 bg-green-50 font-medium text-green-700 dark:border-green-400 dark:bg-green-950/50 dark:text-green-300'
              icon = <Check className="size-4" strokeWidth={2.5} aria-hidden="true" />
            } else if (isWrongChoice) {
              ariaLabel = t('quiz_result_user_incorrect_aria', { answer: label })
              style = 'border-primary bg-primary/5 font-medium text-primary'
            } else if (isCorrectChoice && !isCorrect) {
              ariaLabel = t('quiz_result_correct_answer_aria', { answer: label })
              style = 'font-medium text-green-700 dark:text-green-300'
              icon = <Check className="size-4" strokeWidth={2.5} aria-hidden="true" />
            } else if (!isUserChoice && isCorrect) {
              style = 'text-muted-foreground'
            } else if (!isCorrectChoice && userAnswer == null) {
              style = 'text-muted-foreground'
            }

            return (
              <span
                key={choice}
                role="listitem"
                aria-label={ariaLabel}
                className={`relative inline-flex items-center justify-center rounded-lg border px-4 py-2 text-sm ${style}`}
              >
                {label}
                {icon && <span className="absolute end-3">{icon}</span>}
              </span>
            )
          })}
        </div>

        {explanation != null && (
          <div className="mt-4 rounded-lg bg-muted/40 p-4">
            <p className="mb-1 text-xs font-medium text-muted-foreground">
              {t('quiz_result_explanation_heading')}
            </p>
            <p
              {...getContentLocaleAttributes(contentLocale)}
              className="whitespace-pre-wrap break-words text-sm leading-relaxed"
            >
              {explanation}
            </p>
          </div>
        )}

        <Collapsible className="mt-4">
          <div className="flex flex-wrap gap-2">
            {source && (
              <CollapsibleTrigger asChild>
                <Button variant="outline" size="sm" className="group">
                  {t('quiz_result_show_source_button')}
                  <ChevronDown
                    className="transition-transform group-data-[state=open]:rotate-180"
                    aria-hidden="true"
                  />
                </Button>
              </CollapsibleTrigger>
            )}
            <Button
              variant="ghost"
              size="sm"
              onClick={() =>
                onAsk(
                  t('quiz_result_ask_template', {
                    question: questionText,
                    answer:
                      userAnswer == null
                        ? t('quiz_result_skipped_badge')
                        : formatAnswerLabel(userAnswer),
                    correct_answer: formatAnswerLabel(correctAnswer),
                  })
                )
              }
            >
              <MessageCircle aria-hidden="true" />
              {t('quiz_result_ask_button')}
            </Button>
          </div>
          {source && (
            <CollapsibleContent className="mt-3 space-y-3">
              {/* 教材ファイルがない環境でも根拠を読めるように、教材を開く前に抜粋を見せる */}
              <blockquote
                {...getContentLocaleAttributes(source.documentLocale ?? undefined)}
                className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words border-s-2 border-muted-foreground/30 ps-3 text-sm leading-relaxed"
              >
                {source.excerpt}
              </blockquote>
              <CitationSourceCard {...source} onFileClick={() => onOpenSource(source)} />
            </CollapsibleContent>
          )}
        </Collapsible>
      </div>
    </div>
  )
}
