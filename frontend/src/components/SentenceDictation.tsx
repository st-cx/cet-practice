import { useState } from 'react'
import { compareDictation } from '../dictation'
import type { RecallOutcome } from './RecallRound'

export default function SentenceDictation({ text, ready, play, finish, last }: {
  text: string; ready: boolean; play: () => void; finish: (result: RecallOutcome) => void; last: boolean
}) {
  const [attempt, setAttempt] = useState('')
  const [feedback, setFeedback] = useState<'checked' | 'revealed' | null>(null)
  const edits = feedback === 'checked' ? compareDictation(text, attempt) : []
  const correct = feedback === 'checked' && !edits.length
  return <div className="recall-card">
    <button type="button" disabled={!ready} onClick={play}>播放本句</button>
    <label>听到的英文<textarea lang="en" rows={3} value={attempt} spellCheck={false} autoCorrect="off"
      autoCapitalize="off" maxLength={Math.max(2000, text.length * 2)} readOnly={!!feedback} onChange={e => setAttempt(e.target.value)}/></label>
    {!feedback ? <div className="recall-actions">
      <button className="primary" disabled={!attempt.trim()} onClick={() => setFeedback('checked')}>核对听写</button>
      <button onClick={() => setFeedback('revealed')}>看原句</button>
    </div> : <>
      <div className="recall-feedback" role="status">
        <strong>{correct ? '听写正确' : feedback === 'revealed' ? '已查看原句，本句加入重练' : '对照原句，本句加入重练'}</strong>
        <p lang="en">{text}</p>
        {edits.length > 0 && <ul aria-label="逐词差异">{edits.map((edit, i) => <li key={i}>
          {edit.kind === 'missing' ? <>漏写 <b>{edit.expected}</b></>
            : edit.kind === 'extra' ? <>多写 <b>{edit.typed}</b></> : <>将 <b>{edit.expected}</b> 写成了 <b>{edit.typed}</b></>}
        </li>)}</ul>}
      </div>
      <button className="primary" onClick={() => finish(correct ? 'correct' : 'again')}>{last ? '查看本轮结果' : '下一句'}</button>
    </>}
  </div>
}
