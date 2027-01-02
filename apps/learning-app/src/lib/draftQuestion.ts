/** 遷移先の入力欄に入れておく質問文を、URL に出さずに渡すための navigate の state */
export interface DraftQuestionState {
  draftQuestion: string
}

/** state はほかの画面も自由に入れられるので、形を確かめて読む。質問文がなければ undefined */
export function readDraftQuestion(state: unknown): string | undefined {
  if (typeof state !== 'object' || state === null || !('draftQuestion' in state)) return undefined
  return typeof state.draftQuestion === 'string' ? state.draftQuestion : undefined
}
