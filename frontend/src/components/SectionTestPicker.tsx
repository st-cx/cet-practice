import { useEffect, useRef, useState } from 'react'
import { createSectionTest } from '../api'
import { examOf, paperTitle, sectionLabel, sectionOrder } from '../exam'
import { maxTimerMinutes, timerMinutes } from './AttemptClock'

export default function SectionTestPicker({ paper, onClose, onStart }: {
  paper: any; onClose: () => void; onStart: (id: number) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [strict, setStrict] = useState(false)
  const [minutes, setMinutes] = useState('30')
  const exam = examOf(paper)
  const sections = sectionOrder(exam).filter(section => paper.question_counts?.[section]?.n)
  const limit = timerMinutes(minutes)

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  async function start() {
    if (busy || !selected.length || (strict && limit == null)) return
    setBusy(true)
    setError('')
    try {
      const result = await createSectionTest(paper.paper_key, selected, strict ? limit ?? undefined : undefined)
      onStart(result.session_id)
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return <dialog ref={dialog} className="section-test-picker" aria-labelledby="section-test-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}>
    <h2 id="section-test-title">专项测试</h2>
    <p>{paperTitle(paper)} · 任选一个或多个题型</p>
    <fieldset disabled={busy}>
      <legend className="visually-hidden">选择本次测试的题型</legend>
      {sections.map(section => {
        const missingAudio = section === 'listening' && !paper.has_audio
        return <label key={section}><input type="checkbox" value={section} disabled={missingAudio} checked={selected.includes(section)}
          onChange={event => setSelected(parts => event.target.checked ? [...parts, section] : parts.filter(part => part !== section))}/>
          <span>{sectionLabel(section, exam)}</span><span className="muted small">{missingAudio ? '缺少听力音频' : `${paper.question_counts[section].n} 题`}</span>
        </label>
      })}
    </fieldset>
    <div className="strict-test-setting">
      <label><input type="checkbox" checked={strict} disabled={busy}
        onChange={event => setStrict(event.target.checked)}/><b>严格模考</b></label>
      {strict && <div className="strict-test-limit">
        <label htmlFor="strict-minutes">限时（分钟）</label>
        <input id="strict-minutes" type="number" min={1} max={maxTimerMinutes} step={1} inputMode="numeric"
          disabled={busy} value={minutes} onChange={event => setMinutes(event.target.value)}/>
      </div>}
    </div>
    <p className="hint">{strict
      ? '交卷前锁定解析。开考后持续计时，到点自动交卷。选相同题型可继续未交卷的模考。'
      : '首次查看解析会记入本次测试。选择相同题型，可继续未交卷的测试。'}</p>
    {error && <p role="alert">{error}</p>}
    <div className="section-test-actions"><button type="button" disabled={busy} onClick={onClose}>取消</button>
      <button type="button" className="primary" disabled={busy || !selected.length || (strict && limit == null)} onClick={() => void start()}>
        {busy ? '正在打开…' : strict ? '开始或继续模考' : '开始或继续测试'}
      </button>
    </div>
  </dialog>
}
