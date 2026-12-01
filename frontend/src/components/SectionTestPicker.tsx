import { useEffect, useRef, useState } from 'react'
import { api, createSectionTest, paperDetail } from '../api'
import { examOf, groupLabel, paperTitle, sectionLabel, sectionOrder } from '../exam'
import { maxTimerMinutes, timerMinutes } from './AttemptClock'
import './kaoyanPassages.css'

type Passage = { key: string; numbers: number[]; keyed: number }
type Question = { section: string; group_key: string | null; q_no: number; has_answer: boolean }
function readingPassages(questions: Question[]) {
  const groups = new Map<string, Passage>()
  for (const q of questions) {
    if (q.section !== 'reading1') continue
    const key = q.group_key || 'main'
    const passage = groups.get(key) || { key, numbers: [], keyed: 0 }
    passage.numbers.push(q.q_no)
    if (q.has_answer) passage.keyed++
    groups.set(key, passage)
  }
  return [...groups.values()]
}

export default function SectionTestPicker({ paper, initialSection, onClose, onStart }: {
  paper: any; initialSection?: string; onClose: () => void; onStart: (id: number) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [selected, setSelected] = useState<string[]>(() =>
    initialSection && paper.question_counts?.[initialSection]?.n && (initialSection !== 'listening' || paper.has_audio) ? [initialSection] : [])
  const [groups, setGroups] = useState<Passage[]>([])
  const [chosen, setChosen] = useState<string[] | null>(null)
  const [passageError, setPassageError] = useState(false)
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [strict, setStrict] = useState(false)
  const [minutes, setMinutes] = useState('30')
  const exam = examOf(paper)
  const sections = sectionOrder(exam).filter(section => paper.question_counts?.[section]?.n)
  const limit = timerMinutes(minutes)
  const kaoyan = exam === 'kaoyan'
  const showPassages = kaoyan && selected.includes('reading1')
  const byPassage = showPassages && chosen !== null
  const valid = selected.length > 0 && (!byPassage || chosen.length > 0) && (!strict || limit != null)
  const selectedPassages = groups.filter(g => chosen?.includes(g.key))
  let auto = 0, self = 0, missing = 0
  for (const section of selected) {
    const count = paper.question_counts[section]
    if (section === 'writing' || section === 'translation') { self += count.n; continue }
    const subset = byPassage && section === 'reading1'
    const n = subset ? selectedPassages.reduce((total, g) => total + g.numbers.length, 0) : count.n
    const keyed = subset ? selectedPassages.reduce((total, g) => total + g.keyed, 0) : count.answers
    auto += keyed
    missing += n - keyed
  }

  useEffect(() => {
    if (!showPassages || groups.length) return
    let live = true
    setPassageError(false)
    paperDetail(paper.paper_key).then(data => {
      if (live) setGroups(readingPassages(data.questions))
    }).catch(() => { if (live) setPassageError(true) })
    return () => { live = false }
  }, [paper.paper_key, showPassages, groups.length, retry])

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  async function start() {
    if (busy || !valid) return
    setBusy(true)
    setError('')
    try {
      const duration = strict ? limit ?? undefined : undefined
      const result = byPassage
        ? await api<{ session_id: number }>('/api/sessions/section-test', { method: 'POST', body: JSON.stringify({
          paper_key: paper.paper_key, sections: selected, reading_groups: chosen, strict_minutes: duration,
        }) })
        : await createSectionTest(paper.paper_key, selected, duration)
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
          onChange={event => {
            if (section === 'reading1') setChosen(null)
            const checked = event.target.checked
            setSelected(parts => checked ? [...parts, section] : parts.filter(part => part !== section))
          }}/>
          <span>{sectionLabel(section, exam)}</span><span className="muted small">{missingAudio ? '缺少听力音频' : `${paper.question_counts[section].n} 题`}</span>
        </label>
      })}
    </fieldset>
    {showPassages && <fieldset className="ky-passage-picker" disabled={busy}>
      <legend>阅读范围</legend>
      <div className="ky-passage-options">
        <button type="button" aria-pressed={chosen === null} onClick={() => setChosen(null)}>全部篇目</button>
        {groups.map((g, i) => <button type="button" key={g.key} aria-pressed={!!chosen?.includes(g.key)}
          onClick={() => setChosen(parts => parts?.includes(g.key) ? parts.filter(k => k !== g.key) : [...(parts || []), g.key])}>
          <b>{groupLabel('reading1', g.key) || `第 ${i+1} 篇`}</b>
          <small>{g.numbers.length} 题 · {g.numbers[0]}–{g.numbers[g.numbers.length-1]}</small>
        </button>)}
      </div>
      {passageError ? <span role="status">暂时无法读取篇目。<button type="button" onClick={() => setRetry(r => r + 1)}>重试</button></span>
        : !groups.length && <span role="status">正在读取本卷篇目…</span>}
    </fieldset>}
    {kaoyan && selected.length > 0 && <p className="ky-training-counts" aria-live="polite">
      本次 {auto + self + missing} 题 · 自动判分 {auto} 题 · 自评 {self} 题{missing > 0 && ` · 缺参考答案 ${missing} 题`}
    </p>}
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
      <button type="button" className="primary" disabled={busy || !valid} onClick={() => void start()}>
        {busy ? '正在打开…' : strict ? '开始或继续模考' : '开始或继续测试'}
      </button>
    </div>
  </dialog>
}
