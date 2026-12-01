import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../components/Icon'
import { EXAMS, EXAM_NAME, isExam, paperShort, readExam, saveExam, sectionLabel, type Exam } from '../exam'
import '../learning.css'

type SessionLink = {id: number; mode: string; paper_key: string; date: string}
type Suggested = {paper_key: string; section: string; count: number; weakness: boolean}
type Summary = {
  date:string; papers:number; week:{day:string; independent:number; assisted:number}[]
  sections:{section:string; correct:number; total:number}[]
  active:(SessionLink & {strict:boolean; answered:number}) | null; recent:SessionLink | null
  writing:{id:number; uid:string; paper_key:string; section:string; revised:boolean; date:string} | null
  prompts:('writing'|'translation')[]; listening:string|null
  due:number; batch_size:number; next_due:string | null; transfer:Suggested | null
}
type Goal = {target:number; deadline:string}
type Task = 'transfer'|'recall'|'writing'|'translation'
function readGoal(key:string):Goal {
  try {
    const g=JSON.parse(localStorage.getItem(key)||'{}')
    return {target:[5,10,20,30].includes(g.target)?g.target:10, deadline:/^\d{4}-\d{2}-\d{2}$/.test(g.deadline)?g.deadline:''}
  } catch { return {target:10,deadline:''} }
}
function Board({exam,track}:{exam:Exam;track:string}) {
  const nav=useNavigate()
  const goalKey='learning-goal-'+exam+'-'+track
  const [goal,setGoal]=useState(()=>readGoal(goalKey))
  const [data,setData]=useState<Summary|null>(null), [error,setError]=useState(''), [busy,setBusy]=useState(false)
  const [epoch,setEpoch]=useState(0)
  const query=new URLSearchParams({limit:String(goal.target)})
  if(track)query.set('track',track)
  const url='/api/learning/'+exam
  const qs=query.toString()
  function practiceLink(id:number, mode?:string, revision?:string) {
    const params = new URLSearchParams()
    if (track) params.set('track',track)
    if (revision) params.set('revision',revision)
    const path = mode === 'mock' ? '/mock/' : '/practice/'
    return path + id + (params.size ? '?' + params.toString() : '')
  }
  useEffect(()=>{
    const ac=new AbortController()
    setError('');setData(null)
    api<Summary>(url+'?'+qs,{signal:ac.signal}).then(d=>{if(!ac.signal.aborted)setData(d)}).catch(e=>{if(!ac.signal.aborted)setError(e.message)})
    return ()=>ac.abort()
  },[url,qs,epoch])
  useEffect(()=>{
    const refresh=()=>{if(document.visibilityState==='visible')setEpoch(x=>x+1)}
    document.addEventListener('visibilitychange',refresh)
    const midnight=new Date();midnight.setHours(24,0,1,0)
    const timer=window.setTimeout(refresh,midnight.getTime()-Date.now())
    return ()=>{document.removeEventListener('visibilitychange',refresh);window.clearTimeout(timer)}
  },[epoch])
  function changeGoal(g:Goal){setGoal(g);try{localStorage.setItem(goalKey,JSON.stringify(g))}catch{/* Session-only preference */}}
  async function start(task:Task){
    if(busy)return
    setBusy(true);setError('')
    try {
      const r=await api<{session_id:number}>(url+'/'+task+'?'+qs,{method:'POST'})
      nav(practiceLink(r.session_id))
    } catch(e){setError((e as Error).message)} finally {setBusy(false)}
  }
  const library='/?exam='+exam+(track?'&track='+track:'')
  const button=(task:Task,label:string)=> <button type="button" className="primary" disabled={busy} onClick={()=>start(task)}>{label} <Icon name="arrow" size={15}/></button>
  if(!data)return <div className="card" role="status">{error?<>{error} <button onClick={()=>setEpoch(x=>x+1)}>重新读取</button></>:'正在读取本机作答记录…'}</div>
  const today=data.week[data.week.length-1]
  const gap=goal.deadline?Math.round((Date.parse(goal.deadline)-Date.parse(data.date))/86400000):null
  const transfer=data.transfer
  return <>
    {error&&<p role="alert">{error} <button onClick={()=>setEpoch(x=>x+1)}>刷新</button></p>}
    <section className="learn-today" aria-label="今日学习目标">
      <div><span>{EXAM_NAME[exam]} · {data.date}</span><h2>今日独立作答</h2>
        <strong>{today.independent}<small> / {goal.target} 题</small></strong>
        <progress value={Math.min(today.independent,goal.target)} max={goal.target} aria-label="今日独立作答进度"/>
        <p>{today.assisted?'另有 '+today.assisted+' 道在交卷前查看了解析。':'按已交卷、有答案的客观题统计。当天同题只计一次。'}</p>
      </div>
      <div className="learn-goals"><label>每日目标<select value={goal.target} onChange={e=>changeGoal({...goal,target:Number(e.target.value)})}>{[5,10,20,30].map(n=><option value={n} key={n}>{n} 道题</option>)}</select></label>
        <label>目标日期<input type="date" value={goal.deadline} onChange={e=>changeGoal({...goal,deadline:e.target.value})}/></label>
        <small>{gap!==null&&gap>=0?(gap?'距目标还有 '+gap+' 天':'今天是目标日'):'目标设置保存在本浏览器'}</small>
      </div>
    </section>
    {data.active&&<section className="learn-resume"><Icon name="clock"/><div><strong>{data.active.strict?'继续限时作答':'继续上次练习'}</strong><p>{paperShort(data.active.paper_key)} · 已填 {data.active.answered} 题</p></div><Link className="button" to={practiceLink(data.active.id,data.active.mode)}>回到作答</Link></section>}
    <div className="learn-tasks">
      <section className="card"><Icon name="review"/><h2>到期复练</h2><p>{data.due?'有 '+data.due+' 道错过或看过解析的题需要独立重做。':data.next_due?'下一批在 '+data.next_due+' 到期。':'当前没有到期题目。'}</p>
        {data.due?button('recall','重做 '+data.batch_size+' 题'):<Link to={'/review?exam='+exam}>打开错题本</Link>}
        <details><summary>复练如何安排</summary><p>答错或查看解析的题可立即重练。独立答对后，依次隔 1、3、7 天复测。提前答对不跳过间隔，再次答错会重新开始。</p></details>
      </section>
      <section className="card"><Icon name="target"/><h2>{transfer?.weakness?'换篇练薄弱题型':'练一组新题'}</h2>
        <p>{transfer?paperShort(transfer.paper_key)+' · '+sectionLabel(transfer.section,exam)+' · '+transfer.count+' 题':'当前卷种已没有符合条件的新题组。'}</p>
        {transfer?button('transfer','开始专项训练'):<Link to={library}>选择其他试卷</Link>}
        {transfer&&<small>{transfer.weakness?'近 30 天至少独立答过 3 道，优先练正确率较低的题型。':'从交卷记录里尚未作答或查看解析的同一组真题开始。'}</small>}
      </section>
    </div>
    <div className="learn-tasks">
      <section className="card"><h2>近 7 天独立练习</h2><div className="learn-week">{data.week.map(d=><div key={d.day}><b>{d.independent}</b><progress value={d.independent} max={Math.max(goal.target,...data.week.map(w=>w.independent))} aria-label={d.day+' 独立作答 '+d.independent+' 题'}/><small>{d.day.slice(5)}</small></div>)}</div>
        {data.recent&&<Link to={practiceLink(data.recent.id)}>复盘最近交卷 · {paperShort(data.recent.paper_key)}</Link>}
      </section>
      <section className="card"><h2>近 30 天分题型表现</h2>
        {data.sections.length?<><ul className="learn-scores">{data.sections.map(s=><li key={s.section}><span>{sectionLabel(s.section,exam)}</span><b>{s.correct} / {s.total} 答对</b></li>)}</ul><small>同题取最近一次独立作答，查看解析的作答另计。</small></>:<p>交卷后，这里会列出有独立作答记录的题型与答对题数。</p>}
      </section>
    </div>
    <section className="card learn-links"><h2>继续专项学习</h2>
      {data.writing&&<Link to={practiceLink(data.writing.id,undefined,data.writing.uid)}>{data.writing.revised?'回看二稿':'订正原稿'} · {paperShort(data.writing.paper_key)} {sectionLabel(data.writing.section,exam)}</Link>}
      {data.prompts.map(t=><button key={t} disabled={busy} onClick={()=>start(t)}>练一道{sectionLabel(t,exam)}真题</button>)}
      {data.listening&&<Link to={'/listening/'+encodeURIComponent(data.listening)}>听力精听与听写 · {paperShort(data.listening)}</Link>}
      <Link to={library}>选择真题、专项或整卷</Link><Link to={'/review?tab=vocab&exam='+exam}>复习标记过的生词</Link>
      {exam==='cet4'&&<Link to="/cet4-words">四级高频词 · 12 天</Link>}
    </section>
  </>
}
export default function Learning(){
  const [params,setParams]=useSearchParams()
  const explicit=params.get('exam'),exam=isExam(explicit)?explicit:readExam()
  const track=exam==='kaoyan'&&['one','two','historical'].includes(params.get('track')||'')?params.get('track')!:''
  useEffect(()=>saveExam(exam),[exam])
  return <div className="learn-page">
    <h1>学习安排</h1><div className="learn-switch" aria-label="选择学习考试">
      {EXAMS.map(x=><button key={x.value} aria-pressed={exam===x.value} onClick={()=>setParams({exam:x.value})}>{x.name}</button>)}
      <Link className="button" to="/ielts?tab=exam">雅思四项 <Icon name="arrow" size={14}/></Link>
    </div>
    {exam==='kaoyan'&&<label className="learn-track">考研卷种<select value={track} onChange={e=>setParams({exam,track:e.target.value})}>
      <option value="">全部卷种</option><option value="one">英语一</option><option value="two">英语二</option><option value="historical">早年统考</option></select></label>}
    <Board key={exam+track} exam={exam} track={track}/>
  </div>
}
