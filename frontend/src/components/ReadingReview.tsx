import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import '../readingReview.css'

export const isReading = (s: string) => ['reading1','reading2','matching','cloze'].includes(s)
type Cause = {id:string; name:string; action:string}
type Anchor = {block:number; start:number; end:number; quote:string; kind:string; source?:{page:number;url:string}}
type Reflection = {cause:string; quote:string; note:string; action:string; updated_at:string}
type Review = {uid:string; session:number; session_key:string; answer:string; choice:string; choice_text?:string; answer_text?:string;
  blocks:{text:string;label:string}[]; evidence?:Anchor; personal_evidence?:Anchor; causes:Cause[]; saved?:Reflection;
  distractor:string; correct_reason:string; picked_paragraph?:string; key_changed:boolean}
const blank = {cause:'',quote:'',note:'',action:''}

function EvidenceQuote({item,blocks}:{item:Anchor;blocks:Review['blocks']}) {
  const block=blocks[item.block]
  if(!block)return null
  return <><p className="rr-meta">{item.kind}{block.label && ' · '+block.label+' 段'} {item.source && <a href={item.source.url} target="_blank" rel="noreferrer">查看原卷 PDF 第 {item.source.page} 页</a>}</p>
    <blockquote>{block.text.slice(Math.max(0,item.start-110),item.start)}<mark>{item.quote}</mark>{block.text.slice(item.end,item.end+110)}</blockquote></>
}

export default function ReadingReview({uid,session,initiallyOpen=false,onSaved}:{
  uid:string;session:number;initiallyOpen?:boolean;onSaved?:(id:string,label:string)=>void
}) {
  const [open,setOpen]=useState(initiallyOpen)
  const [data,setData]=useState<Review|null>(null)
  const [form,setForm]=useState(blank)
  const [error,setError]=useState('')
  const [message,setMessage]=useState('')
  const [busy,setBusy]=useState(false)
  const [reload,refresh]=useState(0)
  const loadedVersion=useRef('')
  const path='/api/questions/'+encodeURIComponent(uid)+'/reading-review?session='+session
  useEffect(()=>{
    if(!open) return
    let generation=0
    loadedVersion.current=''
    function load() {
      const version=++generation
      setError('');setMessage('');setData(null)
      if(document.hidden)return
      api<Review>(path).then(r=>{
        if(version!==generation)return
        setData(r)
        const stored=r.session_key+'|'+(r.saved?.updated_at||'')
        if(loadedVersion.current!==stored)setForm(r.saved||blank)
        loadedVersion.current=stored
      }).catch(e=>{if(version===generation)setError(e.message)})
    }
    load()
    document.addEventListener('visibilitychange',load)
    return ()=>{generation++;document.removeEventListener('visibilitychange',load)}
  },[open,path,reload])
  const edit=(k:keyof typeof blank,v:string)=>{setForm(f=>({...f,[k]:v}));setMessage('')}
  async function save(){
    if(!data || !form.cause || busy)return
    setBusy(true);setError('');setMessage('')
    try {
      const payload={cause:form.cause,note:form.note,quote:form.quote,action:form.action,session_key:data.session_key,expected_at:data.saved?.updated_at||null}
      const saved=await api<Reflection>(path,{method:'PUT',body:JSON.stringify(payload)})
      const label=data.causes.find(c=>c.id===saved.cause)?.name||''
      setForm(saved);onSaved?.(saved.cause,label)
      const updated=await api<Review>(path)
      loadedVersion.current=updated.session_key+'|'+saved.updated_at
      if(!document.hidden)setData(updated)
      setMessage('已保存这次作答的复盘')
    }catch(e){setError(e instanceof Error?e.message:'保存失败')}finally{setBusy(false)}
  }
  const ev=data?.evidence
  const cause=data?.causes.find(c=>c.id===form.cause)
  return <section className="reading-review" aria-label="阅读错题复盘">
    <button type="button" aria-expanded={open} onClick={()=>setOpen(v=>!v)}>{open?'收起阅读复盘':'阅读证据与错因'}</button>
    {open && <div className="rr-body">
      {error && <p role="alert">{error} <button type="button" onClick={()=>refresh(v=>v+1)}>重新读取</button></p>}
      {!data && !error && <p role="status">正在核对这道题的作答与原文…</p>}
      {data && <>
        <div className="rr-verdict"><span>当时作答 <b>{data.choice} {data.choice_text}</b></span><span>交卷答案 <b>{data.answer} {data.answer_text}</b></span></div>
        <h4>原文证据</h4>
        {ev ? <EvidenceQuote item={ev} blocks={data.blocks}/>
          : <p>这道题还没有可核实的定位句。可展开本题原文，选取支持答案的一句。</p>}
        {data.personal_evidence && data.personal_evidence.quote!==ev?.quote && <><h4>我保存的原文证据</h4><EvidenceQuote item={data.personal_evidence} blocks={data.blocks}/></>}
        {!!data.blocks.length && <details><summary>展开本题原文上下文</summary>
          {data.blocks.map((b,i)=><p key={i} className="rr-original">{b.label && <b>{b.label}　</b>}{ev?.block===i ? <>{b.text.slice(0,ev.start)}<mark>{ev.quote}</mark>{b.text.slice(ev.end)}</> : b.text}</p>)}</details>}
        {data.key_changed && <p>当前题库的答案或解析与这次交卷不同，请按原卷核对。</p>}
        {data.correct_reason && <><h4>正确答案的依据</h4><p className="rr-prose">{data.correct_reason}</p></>}
        {data.distractor ? <><h4>你选的 {data.choice} 错在哪里</h4><p className="rr-prose">{data.distractor}</p></> :
          data.picked_paragraph ? <details><summary>比较你选的 {data.choice} 段</summary><p>{data.picked_paragraph}</p></details> :
          <p className="rr-meta">这道题暂无针对所选项的单独解析，可对照证据记录自己的判断。</p>}
        <h4>我的错因分析</h4>
        <label>这次错在哪里<select aria-label="这次错在哪里" value={form.cause} onChange={e=>edit('cause',e.target.value)}>
          <option value="">选择实际原因</option>{data.causes.map(c=><option value={c.id} key={c.id}>{c.name}</option>)}</select></label>
        {cause && <p className="rr-meta">复练提示　{cause.action}</p>}
        <label>我选的证据句<textarea maxLength={1000} value={form.quote} placeholder="可粘贴本题原文中的连续文字" onChange={e=>edit('quote',e.target.value)}/></label>
        {ev && ev.quote.length<=1000 && <button className="sm" type="button" onClick={()=>edit('quote',ev.quote)}>采用上面的证据句</button>}
        <label>当时为什么这样选<textarea maxLength={1500} value={form.note} onChange={e=>edit('note',e.target.value)}/></label>
        <label>下次怎么判断<input maxLength={500} value={form.action} onChange={e=>edit('action',e.target.value)}/></label>
        <button className="primary" type="button" disabled={busy||!form.cause} onClick={save}>保存错因分析</button>
        {message && <span role="status">{message}</span>}
      </>}
    </div>}
  </section>
}
