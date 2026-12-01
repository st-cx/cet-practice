import { useState } from 'react'
import { fold } from '../markStats'
import type { RecallOutcome } from './RecallRound'

export default function SpellingPrompt({ word, prompt, reference, source, last, finish, onChecked }: {
  word: string; prompt: string; reference: string; source?: string; last: boolean
  finish: (outcome: RecallOutcome) => void; onChecked?: (correct: boolean) => void
}) {
  const [value, setValue] = useState('')
  const [outcome, setOutcome] = useState<'correct' | 'again' | null>(null)
  function check(correct: boolean) {
    if (outcome) return
    setOutcome(correct ? 'correct' : 'again')
    onChecked?.(correct)
  }
  return <form className="recall-card" onSubmit={e => {
    e.preventDefault()
    if (value.trim()) check(fold(value).trim().replace(/[‐‑]/g, '-') === fold(word))
  }}>
    {source && <p className="muted small">{source}</p>}
    <blockquote>{outcome ? reference : prompt}</blockquote>
    <label>填入英文单词<input lang="en" value={value} readOnly={!!outcome} spellCheck={false} autoCorrect="off"
      autoCapitalize="off" autoComplete="off" maxLength={80} onChange={e => setValue(e.target.value)}/></label>
    {outcome ? <>
      <div className="recall-feedback" role="status">{outcome === 'correct' ? '拼写正确' : '本词加入重练'} · <b lang="en">{word}</b></div>
      <button type="button" className="primary" onClick={() => finish(outcome)}>{last ? '查看本轮结果' : '下一个词'}</button>
    </> : <div className="recall-actions">
      <button type="submit" className="primary" disabled={!value.trim()}>核对拼写</button>
      <button type="button" onClick={() => check(false)}>看答案</button>
    </div>}
  </form>
}
