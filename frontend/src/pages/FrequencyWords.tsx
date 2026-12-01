import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import rows from '../cet4Frequency.json'
import RecallRound from '../components/RecallRound'
import SpellingPrompt from '../components/SpellingPrompt'

type Card = [word: string, ipa: string, meaning: string, papers: number, occurrences: number]
type Rating = 'known' | 'again'
type Progress = { day: number; marks: Record<string, Rating> }
const cards = rows as Card[]
const words = new Set(cards.map(card => card[0]))
// The offline 12-day cards use the same word keys, order and progress format.
const storageKey = 'cet4-12d-360-20261129'
const days = Array.from({ length: 12 }, (_, i) => i + 1)
const forDay = (day: number) => cards.slice((day - 1) * 30, day * 30)

function parseProgress(raw: string): Progress {
  const value = JSON.parse(raw)
  if (!value || (value.format && value.format !== storageKey) || !days.includes(value.day) ||
    !value.marks || typeof value.marks !== 'object' || Array.isArray(value.marks) ||
    !Object.entries(value.marks).every(([word, rating]) => words.has(word) && (rating === 'known' || rating === 'again'))) {
    throw new Error('请选择这份 12 天词表的进度文件。')
  }
  return { day: value.day, marks: value.marks }
}

function readProgress(): Progress | null {
  try { const raw = localStorage.getItem(storageKey); return raw ? parseProgress(raw) : null }
  catch { return null }
}

export default function FrequencyWords() {
  const [progress, setProgress] = useState<Progress>(() => readProgress() || { day: 1, marks: {} })
  const [queue, setQueue] = useState<Card[] | null>(null)
  const [notice, setNotice] = useState('')
  const file = useRef<HTMLInputElement>(null)
  const latest = useRef(progress)
  function save(update: (current: Progress) => Progress) {
    const next = update(readProgress() || latest.current)
    latest.current = next
    setProgress(next)
    try { localStorage.setItem(storageKey, JSON.stringify(next)) }
    catch { setNotice('浏览器无法保存本次进度。返回当天词表后可导出进度文件。') }
  }
  useEffect(() => {
    const sync = (event: StorageEvent) => {
      if (event.key !== storageKey) return
      const next = readProgress()
      if (next) { latest.current = next; setProgress(next) }
    }
    window.addEventListener('storage', sync)
    return () => window.removeEventListener('storage', sync)
  }, [])
  const { day, marks } = progress
  const today = forDay(day)
  const pending = today.filter(([word]) => !marks[word])
  const missed = cards.slice(0, day * 30).filter(([word]) => marks[word] === 'again')
  const prior = [day - 1, day - 3].filter(n => n > 0).flatMap(forDay)

  function exportProgress() {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ format: storageKey, ...latest.current })], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url; link.download = '四级12天词卡进度.json'; link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  async function importProgress(selected?: File) {
    if (!selected) return
    try {
      if (selected.size > 100_000) throw new Error('请选择词卡导出的进度文件。')
      const imported = parseProgress(await selected.text())
      setNotice('词卡进度已合并。相同单词保留本浏览器已有标记。')
      save(current => ({ day: imported.day, marks: { ...imported.marks, ...current.marks } }))
    } catch (e) { setNotice(e instanceof SyntaxError ? '进度文件不是有效的 JSON。' : (e as Error).message) }
    finally { if (file.current) file.current.value = '' }
  }
  return <div className="listening-study">
    <Link to="/review?tab=vocab">返回生词本</Link>
    <header className="page-heading"><h1>四级高频词 · 12 天</h1><p>每天 30 词。根据中文释义拼写，答错或看过答案的词会进入待复习。</p></header>
    {notice && <p role="status">{notice}</p>}
    {queue ? <section className="card recall-panel" aria-label="高频词默写">
      <header><h3>高频词默写</h3><button onClick={() => setQueue(null)}>返回当天词表</button></header>
      <RecallRound items={queue} unit="词" retryLabel="重练未记住的词">{([word, ipa, meaning], finish, last) =>
        <SpellingPrompt word={word} prompt={meaning.replace(new RegExp(`\\b${word}\\b`, 'gi'), '____')}
          reference={[meaning, ipa].filter(Boolean).join(' · ')} last={last} finish={finish}
          onChecked={correct => save(p => ({ ...p, marks: { ...p.marks, [word]: correct ? 'known' : 'again' } }))}/>}
      </RecallRound>
    </section> : <section className="card recall-panel">
      <label className="listening-range">选择学习日<select value={day} onChange={e => {
        const next = Number(e.target.value); save(p => ({ ...p, day: next }))
      }}>{days.map(n => <option key={n} value={n}>第 {n} 天</option>)}</select></label>
      <p>当天已记住 {today.filter(([w]) => marks[w] === 'known').length} 词，待复习 {today.filter(([w]) => marks[w] === 'again').length} 词，未测 {pending.length} 词。</p>
      <div className="recall-actions">
        <button className="primary" onClick={() => setQueue(pending.length ? pending : today)}>
          {pending.length === 30 ? '开始当天默写' : pending.length ? `继续未测词（${pending.length}）` : '重测当天 30 词'}</button>
        {missed.length > 0 && <button onClick={() => setQueue(missed)}>复测待复习（{missed.length}）</button>}
        {prior.length > 0 && <button onClick={() => setQueue(prior)}>复测前期词（{prior.length}）</button>}
      </div>
      <details className="frequency-list"><summary>查看当天 30 个词与释义</summary>
        <ol>{today.map(([word, ipa, meaning, frequency]) => <li key={word}><b lang="en">{word}</b> <small>{ipa} · 出现于 {frequency} 套</small><div>{meaning}</div></li>)}</ol>
      </details>
      <details className="frequency-list"><summary>进度迁移与词表来源</summary>
        <p>进度保存在当前浏览器。换浏览器或从原来的离线词卡迁移时，可以导出进度，再在这里导入。</p>
        <div className="recall-actions"><button onClick={exportProgress}>导出词卡进度</button>
          <button onClick={() => file.current?.click()}>导入词卡进度</button>
          <input hidden type="file" accept=".json,application/json" ref={file} onChange={e => void importProgress(e.target.files?.[0])}/></div>
        <p>按 2021–2025 年四级真题跨卷出现数筛选，去除题面套话、专名和多数基础词。前期复测取前一天和前三天的词。</p>
        <p><a href="https://github.com/yiyisheh/CET4-vocabulary">四级真题词频</a> · <a href="https://github.com/exam-data/CETVocabulary">音标与释义</a> · <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/">整理词表许可 CC BY-NC-SA 4.0</a></p>
      </details>
    </section>}
  </div>
}
