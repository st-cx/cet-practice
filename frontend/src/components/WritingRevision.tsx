import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { paperShort } from '../exam'
import '../writingRevision.css'

type Question = { uid: string; paper_key: string; q_no: number; qtype: string }
type Saved = { text: string; reason: string; updated_at: string }
type Comparison = { session_key: string; prompt: string; original: string; reference: string; saved: Saved | null }

export default function WritingRevision({ sid, questions, initial, onClose }: {
  sid: number; questions: Question[]; initial: string; onClose: () => void
}) {
  const [uid, setUid] = useState(initial)
  const [comparison, setComparison] = useState<Comparison | null>(null)
  const [text, setText] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [visible, setVisible] = useState(false)
  const [retry, setRetry] = useState(0)
  const dialog = useRef<HTMLDialogElement>(null)
  const q = questions.find(item => item.uid === uid)!
  const path = `/api/sessions/${sid}/writing-revision/${encodeURIComponent(uid)}`
  const dirty = !!comparison && (text !== (comparison.saved?.text ?? comparison.original) || reason !== (comparison.saved?.reason ?? ''))

  useEffect(() => {
    dialog.current?.showModal()
    const node = dialog.current
    return () => node?.close()
  }, [])

  useEffect(() => {
    let active = true
    let requestCount = 0
    setComparison(null); setText(''); setReason(''); setStatus(''); setVisible(false)
    let initialized = false
    async function load() {
      const request = ++requestCount
      setVisible(false)
      if (document.hidden) return
      try {
        const next = await api<Comparison>(path)
        if (!active || request !== requestCount || document.hidden) return
        if (!initialized) {
          setComparison(next); setText(next.saved?.text ?? next.original); setReason(next.saved?.reason ?? '')
          initialized = true
        }
        setVisible(true)
      } catch (error) {
        if (active && request === requestCount) setStatus(error instanceof Error ? error.message : '无法打开改稿')
      }
    }
    void load()
    document.addEventListener('visibilitychange', load)
    return () => { active = false; document.removeEventListener('visibilitychange', load) }
  }, [path, retry])

  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  function leave() {
    return !busy && (!dirty || window.confirm('二稿还有未保存的修改。放弃这次修改？'))
  }
  async function save() {
    if (!comparison || !text.trim() || !reason.trim() || busy) return
    setBusy(true); setStatus('')
    try {
      const saved = await api<Saved>(path, { method: 'PUT', body: JSON.stringify({
        session_key: comparison.session_key, text, reason, expected_at: comparison.saved?.updated_at ?? null,
      }) })
      setComparison({ ...comparison, saved }); setStatus('二稿与修改理由已保存')
    } catch (error) {
      setStatus(error instanceof Error ? error.message : '保存失败，请重试')
    } finally { setBusy(false) }
  }

  return <dialog ref={dialog} className="writing-revision" aria-labelledby="revision-heading"
    onCancel={e => { e.preventDefault(); if (leave()) onClose() }}>
    <header><h2 id="revision-heading">写作与翻译改稿</h2><button autoFocus onClick={() => { if (leave()) onClose() }}>关闭改稿</button></header>
    <label>修改哪道题<select value={uid} disabled={busy} onChange={e => {
      if (leave()) { setVisible(false); setUid(e.target.value) }
    }}>{questions.map(item => <option key={item.uid} value={item.uid}>
      {paperShort(item.paper_key)} · {item.qtype === 'essay' ? '写作' : '翻译'} · 第 {item.q_no} 题
    </option>)}</select></label>
    {visible && comparison ? <>
      {comparison.prompt && <details><summary>查看本题题干</summary><p>{comparison.prompt}</p></details>}
      <div className="revision-pair">
        <section><h3>交卷原稿</h3><p>{comparison.original || '交卷时此题留空'}</p></section>
        <section><h3>{q.qtype === 'essay' ? '本题参考范文' : '本题参考译文'}</h3>
          <p>{comparison.reference || '这道题暂缺参考文本，可对照题干修改。'}</p></section>
      </div>
      <label>我的二稿<textarea rows={7} maxLength={30000} disabled={busy} value={text} onChange={e => {setText(e.target.value);setStatus('')}} /></label>
      <label>修改理由<textarea rows={2} maxLength={2000} disabled={busy} value={reason}
        placeholder={q.qtype === 'essay' ? '例如：第二段补了一个例子来支持观点。' : '例如：原句的否定只限定一个分句，二稿调整了否定词的位置。'}
        onChange={e => {setReason(e.target.value);setStatus('')}} /></label>
      <footer><button className="primary" disabled={busy || !text.trim() || !reason.trim() || !dirty} onClick={save}>{busy ? '正在保存…' : '保存二稿'}</button>
        <span role="status">{status || (dirty ? '有未保存的修改' : comparison.saved ? '已保存二稿' : '')}</span></footer>
    </> : <div role="status">{status || '正在读取本题的原稿与参考…'}
      {status && <button onClick={() => { if (leave()) setRetry(v => v + 1) }}>重新读取</button>}</div>}
  </dialog>
}
