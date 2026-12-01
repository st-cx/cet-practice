import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { paperDetail } from '../api'
import { EXAM_NAME, examOf, paperTitle } from '../exam'
import ListeningReplay from '../components/ListeningReplay'
import '../paperFiles.css'

export default function ListeningStudy() {
  const { key = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    paperDetail(key).then(result => { if (active) setData(result) })
      .catch(e => { if (active) setError(e.message) })
    return () => { active = false }
  }, [key])

  const material: any = Object.values(data?.sections.listening || {})[0]
  const groups: { from: number; to: number }[] = material?.content.groups || []
  const numbers: { q_no: number }[] = (data?.questions || []).filter((q: any) => q.section === 'listening')
  const ranges = groups.length ? groups : numbers.map(q => ({ from: q.q_no, to: q.q_no }))
  const requested = Number(params.get('number'))
  const selected = ranges.find(range => range.from <= requested && requested <= range.to) || ranges[0]
  return <div className="listening-study">
    <Link to="/">返回试卷库</Link>
    <header className="page-heading"><h1>听力精听</h1><p>{EXAM_NAME[examOf(key)]} · {paperTitle(key)}</p></header>
    {error ? <p role="alert">{error}</p> : !data ? <p role="status">正在读取试卷…</p> : selected ? <>
      <label className="listening-range">选择听力篇目<select value={selected.from}
        onChange={event => setParams({ number: event.target.value }, { replace: true })}>
        {ranges.map(range => <option value={range.from} key={range.from}>第 {range.from}{range.to !== range.from && `–${range.to}`} 题</option>)}
      </select></label>
      <ListeningReplay key={selected.from} paperKey={key} number={selected.from} material={material} studyPage/>
    </> : <p>本套卷没有听力题目。</p>}
  </div>
}
