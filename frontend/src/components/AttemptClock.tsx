import { useRef, useState } from 'react'
import Icon from './Icon'

type ClockMode = 'up' | 'down'
export const maxTimerMinutes = 240

export function timerMinutes(value: string): number | null {
  const minutes = Number(value)
  return Number.isInteger(minutes) && minutes >= 1 && minutes <= maxTimerMinutes ? minutes : null
}

function read(key: string) {
  try { return localStorage.getItem(key) } catch { return null }
}

function store(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* The choice still works in this tab. */ }
}

export function clockText(seconds: number) {
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  const withZero = (n: number) => String(n).padStart(2, '0')
  return `${hours ? `${hours}:` : ''}${withZero(minutes)}:${withZero(seconds % 60)}`
}

export function useClockMode(sessionKey: string, fallback: ClockMode) {
  const key = `cet-clock-mode:${sessionKey}`
  const [mode, setMode] = useState<ClockMode>(() => {
    const value = read(key)
    return value === 'up' || value === 'down' ? value : fallback
  })
  return { mode, choose: (next: ClockMode) => { setMode(next); store(key, next) } }
}

export function ClockModeSwitch({ mode, choose }: ReturnType<typeof useClockMode>) {
  return <div className="clock-switch" role="group" aria-label="计时显示">
    <button type="button" aria-pressed={mode === 'up'} onClick={() => choose('up')}>正计时</button>
    <button type="button" aria-pressed={mode === 'down'} onClick={() => choose('down')}>倒计时</button>
  </div>
}

export default function AttemptClock({ sessionKey, elapsed, strictLimit, strictLeft, submitted }: {
  sessionKey: string; elapsed: number; strictLimit: number | null; strictLeft: number | null; submitted: boolean
}) {
  const strict = strictLimit !== null
  const display = useClockMode(sessionKey, strict ? 'down' : 'up')
  const goalKey = `cet-clock-goal:${sessionKey}`
  const [goal, setGoal] = useState(() => timerMinutes(read(goalKey) || '') ?? 30)
  const [draft, setDraft] = useState(String(goal))
  const editor = useRef<HTMLDetailsElement>(null)
  const remaining = strictLeft ?? Math.max(0, (strictLimit ?? goal * 60) - elapsed)
  const countdown = display.mode === 'down'

  return <div className="attempt-clock">
    <output className="timer" role="timer" aria-label={countdown ? '剩余时间' : '已用时间'}>
      <Icon name="clock" size={16}/>{clockText(countdown ? remaining : elapsed)}
    </output>
    <ClockModeSwitch {...display}/>
    {!strict && !submitted && countdown && <details className="clock-target" ref={editor}>
      <summary onClick={() => setDraft(String(goal))}>设定时长</summary>
      <form className="clock-target-editor" onSubmit={event => {
        event.preventDefault()
        const next = timerMinutes(draft)
        if (next == null) return
        setGoal(next)
        store(goalKey, String(next))
        if (editor.current) editor.current.open = false
        editor.current?.querySelector('summary')?.focus()
      }}>
        <label>目标用时（分钟） <input type="number" min={1} max={maxTimerMinutes} step={1} value={draft}
          onChange={event => setDraft(event.target.value)} required inputMode="numeric"/></label>
        <button type="submit" className="primary" disabled={timerMinutes(draft) == null}>应用</button>
      </form>
    </details>}
    {!strict && !submitted && countdown && remaining === 0 && <span className="clock-time-up" role="status">已到设定时间</span>}
  </div>
}
