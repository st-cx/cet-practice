import { useEffect, useState } from 'react'
import { ApiError, vocabularyExample, type VocabularyExample } from '../api'
import { examOf, paperTitle, sectionLabel } from '../exam'
import RecallRound, { type RecallOutcome } from './RecallRound'
import SpellingPrompt from './SpellingPrompt'

type Source = { id: string; paper_key: string; section: string; question_no?: number }
export type VocabularyItem = [word: string, sources: Source[]]
type Found = { example: VocabularyExample; mark: Source }

function WordPrompt({ item: [word, sources], finish, last }: {
  item: VocabularyItem; finish: (outcome: RecallOutcome) => void; last: boolean
}) {
  const [found, setFound] = useState<Found | null>(null)
  const [notice, setNotice] = useState('')
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [checking, setChecking] = useState(false)
  useEffect(() => {
    const recheck = () => {
      if (document.visibilityState === 'visible') { setChecking(true); setRetry(n => n + 1) }
    }
    document.addEventListener('visibilitychange', recheck)
    return () => document.removeEventListener('visibilitychange', recheck)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    setNotice(''); setFailed(false)
    async function load() {
      let locked = false
      // A word may be marked in several papers. Try its next real source when one is unavailable.
      for (const mark of sources) {
        if (controller.signal.aborted) return
        try {
          const { example } = await vocabularyExample(mark.id, controller.signal)
          if (controller.signal.aborted) return
          if (example) { setFound({ example, mark }); return }
        } catch (e) {
          if (controller.signal.aborted) return
          if (e instanceof ApiError && e.status === 404) continue
          if (e instanceof ApiError && e.status === 409) { locked = true; continue }
          setFound(null); setFailed(true); setNotice('读取例句失败，请重试。'); return
        }
      }
      setFound(null); setNotice(locked ? '对应题型正在模考，交卷后可练习。' : '这个词的标记来源里暂无可用例句。')
    }
    void load().finally(() => { if (!controller.signal.aborted) setChecking(false) })
    return () => controller.abort()
  }, [sources, retry])

  if (!found) return <div className="recall-card">
    <p role={failed ? 'alert' : 'status'}>{notice || '正在读取真题例句…'}</p>
    {failed && <button onClick={() => setRetry(n => n + 1)}>重试</button>}
    {notice && <button onClick={() => finish('unavailable')}>{last ? '查看本轮结果' : '跳过本词'}</button>}
  </div>
  const { example, mark } = found
  const location = [paperTitle(mark), sectionLabel(mark.section, examOf(mark)), example.source]
  if (mark.question_no != null) location.push(`标记于第 ${mark.question_no} 题`)
  return <div hidden={checking}><SpellingPrompt key={mark.id} word={word} source={location.join(' · ')}
    prompt={example.prompt} reference={example.sentence} last={last} finish={finish}/></div>
}

export default function VocabularyDrill({ items, onClose }: { items: VocabularyItem[]; onClose: () => void }) {
  return <section className="card recall-panel" aria-label="真题例句填词">
    <header><h3>真题例句填词</h3><button type="button" onClick={onClose}>返回生词本</button></header>
    <RecallRound items={items} unit="词" retryLabel="重练未记住的词">{(item, finish, last) =>
      <WordPrompt item={item} finish={finish} last={last}/>}
    </RecallRound>
  </section>
}
