import { useEffect, useRef, useState } from 'react'
import { ApiError, getScratch, saveScratch, type ScratchData, type ScratchEntry } from '../api'
import { sectionLabel, type Exam } from '../exam'

type Draft = Pick<ScratchEntry, 'text' | 'revision'>
type Props = { sid: number; exam: Exam; activeSection: string; sections: string[] }
const empty: ScratchEntry = { text: '', revision: 0, updated_at: null }
const draftKey = (key: string, section: string) => `cet-scratch:${key}:${section}`

function readLocal(key: string): Draft | undefined {
  try {
    const draft = JSON.parse(localStorage.getItem(key) || 'null')
    if (typeof draft?.text === 'string' && Number.isInteger(draft.revision)) return draft
  } catch { /* The server copy is still available. */ }
}

function writeLocal(key: string, draft?: Draft) {
  try {
    if (draft) localStorage.setItem(key, JSON.stringify(draft))
    else localStorage.removeItem(key)
    return true
  } catch { return false }
}

export default function ScratchDrawer({ sid, exam, activeSection, sections }: Props) {
  const [open, setOpen] = useState(false)
  const [chosen, setChosen] = useState('')
  const [data, setData] = useState<ScratchData | null>(null)
  const [pending, setPending] = useState<Record<string, Draft>>({})
  const [issues, setIssues] = useState<Record<string, string>>({})
  const [conflicts, setConflicts] = useState<Record<string, ScratchEntry>>({})
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const snapshot = useRef<ScratchData | null>(null)
  const drafts = useRef<Record<string, Draft>>({})
  const timers = useRef(new Map<string, number>())
  const saving = useRef(new Set<string>())
  const alive = useRef(true)
  const button = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const available = data ? sections.filter(section => data.sections.includes(section)) : sections
  const section = available.includes(chosen) ? chosen : available.includes(activeSection) ? activeSection : available[0]
  const ready = !!data

  useEffect(() => {
    alive.current = true
    const scheduled = timers.current
    return () => {
      alive.current = false
      scheduled.forEach(timer => window.clearTimeout(timer))
      scheduled.clear()
    }
  }, [])
  useEffect(() => {
    if (open && ready) input.current?.focus({ preventScroll: true })
  }, [open, ready])
  useEffect(() => setChosen(''), [activeSection])

  function publishDraft(part: string, draft?: Draft, previous?: Draft) {
    if (!snapshot.current) return
    if (draft) drafts.current[part] = draft
    else delete drafts.current[part]
    if (alive.current) setPending({ ...drafts.current })
    const key = draftKey(snapshot.current.session_key, part)
    const local = previous && readLocal(key)
    if (previous && local && (local.text !== previous.text || local.revision !== previous.revision)) return true
    return writeLocal(key, draft)
  }

  function report(part: string, text: string, conflict?: ScratchEntry) {
    if (!alive.current) return
    setIssues(previous => ({ ...previous, [part]: text }))
    setConflicts(previous => {
      const next = { ...previous }
      if (conflict) next[part] = conflict
      else delete next[part]
      return next
    })
  }

  async function flush(part: string) {
    window.clearTimeout(timers.current.get(part))
    timers.current.delete(part)
    const current = snapshot.current
    const draft = drafts.current[part]
    if (!current || !draft || saving.current.has(part)) return
    saving.current.add(part)
    let saved = false
    try {
      const entry = await saveScratch(sid, part, current.session_key, draft)
      const next = { ...current, drafts: { ...snapshot.current!.drafts, [part]: entry } }
      snapshot.current = next
      if (alive.current) setData(next)
      const latest = drafts.current[part]
      publishDraft(part, latest === draft ? undefined : { ...latest, revision: entry.revision }, latest)
      report(part, '')
      saved = true
    } catch (error) {
      let conflict: ScratchEntry | undefined
      if (error instanceof ApiError && error.status === 409) {
        const remote = await getScratch(sid).catch(() => null)
        if (remote?.session_key === current.session_key) conflict = remote.drafts[part] || empty
      }
      report(part, conflict ? '另一窗口已更新这份草稿。' : '草稿未同步，请重试。', conflict)
    } finally {
      saving.current.delete(part)
    }
    if (saved && drafts.current[part] && alive.current) void flush(part)
  }

  async function load() {
    if (loading || snapshot.current) return
    setLoading(true)
    setLoadError('')
    try {
      const current = await getScratch(sid)
      if (!alive.current) return
      snapshot.current = current
      setData(current)
      for (const part of current.sections) {
        const recovered = readLocal(draftKey(current.session_key, part))
        if (recovered) drafts.current[part] = recovered
      }
      setPending({ ...drafts.current })
      Object.keys(drafts.current).forEach(part => void flush(part))
    } catch {
      if (alive.current) setLoadError('草稿加载失败。')
    } finally {
      if (alive.current) setLoading(false)
    }
  }

  function edit(text: string) {
    if (!snapshot.current || !section) return
    const revision = drafts.current[section]?.revision ?? snapshot.current.drafts[section]?.revision ?? 0
    const stored = publishDraft(section, { text, revision })
    if (conflicts[section]) return
    report(section, stored ? '' : '草稿正在尝试同步，请在保存后关闭页面。')
    window.clearTimeout(timers.current.get(section))
    timers.current.set(section, window.setTimeout(() => void flush(section), 350))
  }

  function close() {
    Object.keys(drafts.current).filter(part => !conflicts[part]).forEach(part => void flush(part))
    setOpen(false)
    requestAnimationFrame(() => button.current?.focus())
  }

  function resolveConflict() {
    if (!section || !conflicts[section] || !drafts.current[section]) return
    publishDraft(section, { ...drafts.current[section], revision: conflicts[section].revision })
    report(section, '')
    void flush(section)
  }

  const entry = section && (pending[section] || data?.drafts[section] || empty)
  return <div className="scratch-dock">
    {open && <section id="scratch-pad" className="scratch-panel" aria-labelledby="scratch-title"
      onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); close() } }}>
      <header><h2 id="scratch-title">草稿记录</h2><button type="button" onClick={close}>收起</button></header>
      {loading && <p role="status">正在加载草稿…</p>}
      {loadError && <p role="alert">{loadError} <button type="button" onClick={() => void load()}>重试加载</button></p>}
      {data && section && entry && <>
        <div className="scratch-control"><label htmlFor="scratch-part">草稿题型</label>
          <select id="scratch-part" value={section} onChange={event => { setChosen(event.target.value); input.current?.focus() }}>
            {available.map(part => <option value={part} key={part}>{sectionLabel(part, exam)}</option>)}
          </select>
        </div>
        <textarea ref={input} aria-label="草稿正文" placeholder="记下听力线索、阅读定位或写作提纲…" rows={8}
          maxLength={30000} value={entry.text} onChange={event => edit(event.target.value)}/>
        <p className="scratch-status" role="status">{issues[section] || (pending[section] ? '正在保存…' : data.drafts[section]?.updated_at ? '已保存' : '输入后自动保存')}</p>
        {conflicts[section] ? <details><summary>查看另一窗口的草稿</summary><pre>{conflicts[section].text || '空白草稿'}</pre>
          <button type="button" onClick={resolveConflict}>保存当前输入的版本</button>
        </details> : issues[section] && <button type="button" onClick={() => void flush(section)}>重试保存</button>}
      </>}
    </section>}
    <button ref={button} type="button" className="primary scratch-toggle" aria-expanded={open} aria-controls={open ? 'scratch-pad' : undefined}
      onClick={() => { if (open) close(); else { setChosen(''); setOpen(true); void load() } }}>草稿记录</button>
  </div>
}
