import { Fragment, useState, type ReactNode } from 'react'

export type RecallOutcome = 'correct' | 'again' | 'unavailable'

/** One independent first attempt per item. A second round contains only the misses. */
export default function RecallRound<T>({ items, unit, retryLabel, children }: {
  items: T[]
  unit: string
  retryLabel: string
  children: (item: T, finish: (outcome: RecallOutcome) => void, last: boolean) => ReactNode
}) {
  const [queue, setQueue] = useState(items)
  const [outcomes, setOutcomes] = useState<RecallOutcome[]>([])
  const index = outcomes.length
  if (index < queue.length) return <>
    <p className="recall-progress">第 {index + 1} / {queue.length} {unit}</p>
    <Fragment key={index}>{children(queue[index], outcome => setOutcomes([...outcomes, outcome]), index + 1 === queue.length)}</Fragment>
  </>

  const misses = queue.filter((_, i) => outcomes[i] === 'again')
  const unavailable = outcomes.filter(v => v === 'unavailable').length
  return <div className="recall-summary" role="status">
    <h3>本轮完成</h3>
    <p>首次答对 {queue.length - misses.length - unavailable} {unit} · 待重练 {misses.length} {unit}
      {unavailable > 0 && ` · 暂不可练 ${unavailable} ${unit}`}</p>
    {misses.length > 0 && <button className="primary" onClick={() => { setQueue(misses); setOutcomes([]) }}>{retryLabel}（{misses.length}）</button>}
  </div>
}
