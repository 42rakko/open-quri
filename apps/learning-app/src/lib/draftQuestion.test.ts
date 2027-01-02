import { describe, expect, it } from 'vitest'
import { readDraftQuestion, type DraftQuestionState } from './draftQuestion'

describe('readDraftQuestion', () => {
  it('渡された質問文を返す', () => {
    const state: DraftQuestionState = { draftQuestion: 'なぜですか' }
    expect(readDraftQuestion(state)).toBe('なぜですか')
  })

  it.each([null, undefined, 'text', {}, { draftQuestion: 1 }])(
    '質問文のない state（%j）なら undefined を返す',
    (state) => {
      expect(readDraftQuestion(state)).toBeUndefined()
    }
  )
})
