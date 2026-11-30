import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { getSession, saveState, submitSession } from '../api'
import MaterialPanel from '../components/MaterialPanel'
import MarkableMaterial from '../components/MarkableMaterial'
import ScratchDrawer from '../components/ScratchDrawer'
import { ClockModeSwitch, clockText, useClockMode } from '../components/AttemptClock'
import { examOf, EXAM_NAME, paperTitle, sectionLabel } from '../exam'
import { SessionSaver } from '../sessionSaver'
import '../mock.css'

const phaseLabel = { writing: '写作', listening: '听力', remaining: '阅读与翻译', finished: '交卷' }
type Phase = keyof typeof phaseLabel
type Clock = { phase: Phase, sections: string[], phase_left_sec: number, total_left_sec: number,
  phase_elapsed_sec: number, elapsed_sec: number, listen_offset_sec: number | null }
type Choice = { key: string, text: string }
type Question = { uid: string, q_no: number, qtype: string, section: string, stem: string, options: Choice[], group_key: string }

function MockClocks({ sessionKey, timing, stageLeft, totalLeft, children }: {
  sessionKey: string; timing: Clock; stageLeft: number; totalLeft: number; children: React.ReactNode
}) {
  const display = useClockMode(sessionKey, 'down')
  const countdown = display.mode === 'down'
  const stageElapsed = timing.phase_elapsed_sec + timing.phase_left_sec - stageLeft
  const totalElapsed = timing.elapsed_sec + timing.total_left_sec - totalLeft
  return <div className="mock-clocks">
    <span>本阶段 <output role="timer" aria-label={countdown ? '本阶段剩余时间' : '本阶段已用时间'}>
      {clockText(countdown ? stageLeft : stageElapsed)}
    </output></span>
    <span>全场 <output role="timer" aria-label={countdown ? '全场剩余时间' : '全场已用时间'}>
      {clockText(countdown ? totalLeft : totalElapsed)}
    </output></span>
    <ClockModeSwitch {...display}/>
    {children}
  </div>
}

function Listening({ url, initialOffset }: { url: string, initialOffset: number }) {
  const audio = useRef<HTMLAudioElement>(null)
  const anchor = useRef(performance.now())
  const [status, setStatus] = useState<'loading' | 'ready' | 'playing' | 'ended' | 'error'>('loading')

  async function playFromClock() {
    const player = audio.current
    if (!player || !Number.isFinite(player.duration)) return
    const offset = initialOffset + (performance.now() - anchor.current) / 1000
    if (offset >= player.duration) { setStatus('ended'); return }
    player.currentTime = offset
    player.playbackRate = 1
    try { await player.play(); setStatus('playing') }
    catch { setStatus(current => current === 'error' ? 'error' : 'ready') }
  }

  return <div className="card mock-audio" aria-label="模考听力">
    <audio ref={audio} src={url} preload="auto" onLoadedMetadata={() => void playFromClock()}
      onEnded={() => setStatus('ended')} onError={() => setStatus('error')}/>
    {status === 'loading' && <p role="status">正在载入本地听力…</p>}
    {status === 'ready' && <button className="primary" onClick={() => void playFromClock()}>从当前考场进度开始播放</button>}
    {status === 'playing' && <p role="status">听力正在按考场进度播放</p>}
    {status === 'ended' && <p role="status">本场录音已播放完毕</p>}
    {status === 'error' && <p role="alert">听力文件加载失败。可刷新页面重试，考场计时会继续。</p>}
  </div>
}

export default function MockExam() {
  const sid = Number(useParams().sid)
  const saver = useMemo(() => new SessionSaver(payload => saveState(sid, payload)), [sid])
  const [data, setData] = useState<any>(null)
  const [answer, setAnswer] = useState<Record<string, string>>({})
  const [anchor, setAnchor] = useState(performance.now())
  const [now, setNow] = useState(anchor)
  const [selectedSection, setSection] = useState('')
  const [selectedBlank, setBlank] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [saveStatus, setSaveStatus] = useState('已同步')
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const saveTimer = useRef<number>()
  const request = useRef<number>(0)

  const refresh = useCallback(async () => {
    const generation = ++request.current
    try {
      const next = await getSession(sid)
      if (generation !== request.current) return
      const timestamp = performance.now()
      const session = next.session
      saver.initialize({ answers: session.answers, current_uid: null, elapsed_sec: session.elapsed_sec,
        audio_pos: session.audio_pos, audio_paper_key: session.audio_paper_key }, session.state_revision)
      setAnswer(session.answers)
      setAnchor(timestamp)
      setNow(timestamp)
      setData(next)
      setError('')
      setConfirming(false)
    } catch (e) { if (generation === request.current) setError((e as Error).message) }
  }, [sid, saver])

  const persist = useCallback(async () => {
    window.clearTimeout(saveTimer.current)
    if (!saver.dirty) return true
    try {
      await saver.save()
      setSaveStatus('已保存')
      return true
    } catch (e) {
      setSaveStatus('有作答尚未同步')
      setError((e as Error).message)
      return false
    }
  }, [saver])

  useEffect(() => {
    void refresh()
    const clock = window.setInterval(() => setNow(performance.now()), 250)
    const beacon = () => {
      if (!saver.dirty) return
      const payload = saver.latestPayload()
      if (payload) navigator.sendBeacon(`/api/sessions/${sid}`, new Blob([JSON.stringify(payload)], { type: 'application/json' }))
    }
    window.addEventListener('pagehide', beacon)
    return () => {
      request.current += 1
      window.clearInterval(clock)
      window.clearTimeout(saveTimer.current)
      beacon()
      window.removeEventListener('pagehide', beacon)
    }
  }, [refresh, saver, sid])

  const timing: Clock | undefined = data?.session.mock
  const elapsedHere = Math.floor(Math.max(0, now - anchor) / 1000)
  const stageLeft = Math.max(0, (timing?.phase_left_sec ?? 0) - elapsedHere)
  const totalLeft = Math.max(0, (timing?.total_left_sec ?? 0) - elapsedHere)
  const changing = !!timing && timing.phase !== 'finished' && stageLeft === 0
  useEffect(() => {
    if (!changing) return
    void refresh()
    const retry = window.setInterval(() => void refresh(), 1500)
    return () => window.clearInterval(retry)
  }, [changing, refresh])

  if (!data) return <div className="card mock-loading">
    <h1>{error ? '考场加载失败' : '正在进入考场'}</h1>
    {error && <><p role="alert">{error}</p><button onClick={() => void refresh()}>重试</button></>}
    {' '}<Link to="/">试卷库</Link>
  </div>
  if (!timing || data.session.submitted_at) return <Navigate to={`/practice/${sid}`} replace/>

  const { paper } = data
  const exam = examOf(paper)
  const section = timing.sections.includes(selectedSection) ? selectedSection : timing.sections[0]
  const questions: Question[] = data.questions
  const inSection = questions.filter(q => q.section === section)
  const focused = inSection.find(q => q.q_no === selectedBlank) || inSection.find(q => q.uid === saver.progress.current_uid) || inSection[0]
  const materials = data.sections[section] || {}
  const mat: any = materials[inSection[0]?.group_key] || Object.values(materials)[0]
  const wordAnswer = Object.fromEntries(inSection.map(q => [q.q_no, answer[q.uid]]))
  const disabled = changing || busy || !!saver.conflict

  function choose(uid: string, value: string) {
    if (disabled) return
    const next = { ...saver.progress.answers, [uid]: value }
    saver.update({ answers: next, current_uid: uid })
    setAnswer(next)
    setSaveStatus('正在保存')
    window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => void persist(), 150)
  }

  function focusQuestion(question: Question) {
    setSection(question.section)
    setBlank(question.q_no)
    requestAnimationFrame(() => document.getElementById(`mock-${question.uid}`)?.focus())
  }

  async function submit() {
    setBusy(true)
    try {
      if (!await persist()) return
      await submitSession(sid)
      await refresh()
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false); setConfirming(false) }
  }

  return <div className="mock-page">
    <header className="card mock-toolbar">
      <div><Link to="/">试卷库</Link><h1>{EXAM_NAME[exam]}全真模考</h1><p>{paperTitle(paper)} · {phaseLabel[timing.phase]}</p></div>
      <MockClocks sessionKey={data.session.session_key} timing={timing} stageLeft={stageLeft} totalLeft={totalLeft}>
        {timing.phase === 'remaining' && <button className="primary" disabled={disabled} onClick={() => setConfirming(true)}>交卷</button>}
      </MockClocks>
    </header>
    {confirming && <div className="notice" role="region" aria-label="确认交卷">
      <p>确认结束本场模考？</p><button className="primary" disabled={busy} onClick={() => void submit()}>确认交卷</button>
      {' '}<button disabled={busy} onClick={() => setConfirming(false)}>继续作答</button>
    </div>}
    {error && <div className="notice error" role="alert">{error}{' '}
      {saver.dirty && !saver.conflict && !changing && <button onClick={() => void persist()}>重试保存</button>}
      <button onClick={() => void refresh()}>同步考场</button>
    </div>}
    {changing && <p role="status">正在切换考场阶段…</p>}
    {timing.phase === 'listening' && data.audio_url && <Listening url={data.audio_url} initialOffset={timing.listen_offset_sec ?? 0}/>}
    {timing.phase === 'listening' && !data.audio_url && <p role="alert">这套卷的本地听力文件暂时找不到。</p>}
    <div className="mock-nav">
      <div className="section-tabs" role="group" aria-label="当前阶段题型">{timing.sections.map(key =>
        <button key={key} type="button" aria-pressed={key === section} onClick={() => setSection(key)}>{sectionLabel(key, exam)}</button>)}</div>
      <details className="card mock-answer-card"><summary>答题卡 · 当前阶段 {questions.filter(q => answer[q.uid]?.trim()).length}/{questions.length}</summary>
        <div>{questions.map(q => <button key={q.uid} aria-label={`${sectionLabel(q.section, exam)}第 ${q.q_no} 题`} onClick={() => focusQuestion(q)}
          className={answer[q.uid]?.trim() ? 'answered' : ''}>{q.q_no <= 55 && !['writing', 'translation'].includes(q.section) ? q.q_no : sectionLabel(q.section, exam)}</button>)}</div>
      </details>
    </div>
    <MarkableMaterial key={section} paper={paper.paper_key} section={section} questionUid={focused?.uid}>
    <div className="mock-columns">
      <MaterialPanel section={section} mat={mat} selectedBlank={selectedBlank} paperKey={paper.paper_key} wordAnswer={wordAnswer}
        onBlankClick={number => { const question = inSection.find(q => q.q_no === number); if (question) focusQuestion(question) }}
        showTranscript={false} disabled={disabled}/>
      <section className="mock-questions" aria-label="当前题型作答">{inSection.map(q => {
        const subjective = ['writing', 'translation'].includes(q.section)
        const options: Choice[] = q.section === 'cloze' ? mat?.content.word_bank || []
          : q.section === 'matching' ? (mat?.content.paragraphs || []).map((p: {label: string}) => ({ key: p.label, text: '' })) : q.options
        const markBase = 1000 + q.q_no * 100
        return <article className="card mock-question" tabIndex={-1} key={q.uid} id={`mock-${q.uid}`} data-question-uid={q.uid}>
          <h2>{subjective ? sectionLabel(q.section, exam) : `第 ${q.q_no} 题`}</h2>
          {q.stem && !subjective && <p data-mark-index={markBase}>{q.stem}</p>}
          {subjective ? <textarea rows={13} aria-label={`${sectionLabel(q.section, exam)}作答`} disabled={disabled}
            onBlur={() => void persist()} onChange={event => choose(q.uid, event.target.value)} value={answer[q.uid] || ''}/>
            : <div className={`mock-options${q.section === 'cloze' || q.section === 'matching' ? ' compact' : ''}`}>
              {options.map((option, index) => <button key={option.key} type="button" disabled={disabled}
                aria-pressed={answer[q.uid] === option.key} onClick={event => {
                  if (!event.detail || window.getSelection()?.isCollapsed) choose(q.uid, option.key)
                }}>
                <b>{option.key}.</b> <span data-mark-index={markBase + 1 + index}>{option.text}</span>
              </button>)}
            </div>}
        </article>
      })}<p className="muted small" role="status">{saveStatus}</p></section>
    </div>
    </MarkableMaterial>
    <ScratchDrawer key={sid} sid={sid} exam={exam} activeSection={section} sections={timing.sections}/>
  </div>
}
