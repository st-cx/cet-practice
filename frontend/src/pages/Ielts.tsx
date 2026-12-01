import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Icon from '../components/Icon'
import '../ielts.css'

type Paper = { id: string; test: number; type: 'graded'|'paper'|'pages'; role: string; sections: Record<string, number> }
type AudioPart = { id: string; part: number; format: string; probed: boolean }
type Book = { book: number; file: string; pages: number; tests: Paper[]; note: string; audio: { test: number; parts: AudioPart[] }[] }
type Source = { id: string; title: string; kind: string; url: string; checked?: string; last_success?: string; error?: string; editions?: string[] }
type Attachment = { id: string; title: string; url: string; format?: string; offline: boolean; sources: string[] }
type Library = { books: Book[]; sources: Source[]; items: Attachment[]; engine: boolean; checked?: string }
const skills = [['L','听力','listening'], ['R','阅读','reading'], ['W1','写作 Task 1','w1'], ['W2','写作 Task 2','w2'], ['S','口语','speaking']]
const tabs = [['exam','在线作答'], ['book','原书与录音'], ['official','官方资料']]
const urlFor = (id: string) => '/api/ielts/files/' + encodeURIComponent(id)
const stamp = (value: string) => new Date(value).toLocaleString('zh-CN', { month:'long', day:'numeric', hour:'2-digit', minute:'2-digit' })

function PaperLink({book, page, label}: {book: Book; page?: number; label: string}) {
  return <a className="button" href={urlFor(book.file)+(page ? '#page='+page : '')} target="_blank" rel="noreferrer">{label}</a>
}

function Official({data}: {data: Library}) {
  const [source,setSource] = useState('')
  const [search,setSearch] = useState('')
  const category = (item: Attachment) => {
    const url = item.url.toLowerCase()
    if (url.endsWith('.zip')) return '剑桥样卷包'
    const part = url.includes('listening') ? '听力' : url.includes('reading') ? '阅读' : url.includes('writing') ? '写作' : url.includes('speaking') ? '口语' : '备考'
    const type = url.includes('answer-key') ? '答案' : url.includes('transcript') ? '原文' : url.includes('sample') ? '样题' : '指南'
    return part + type
  }
  const shown = data.items.filter(i => (!source || i.sources.includes(source)) && (i.title+' '+category(i)+' '+i.url).toLowerCase().includes(search.toLowerCase().trim()))
  return <>
    <div className="ielts-section-head"><h2>官方备考资料</h2><span>{data.items.filter(i=>i.offline).length} 份可离线打开</span></div>
    {data.checked && <p className="muted">上次检查 {stamp(data.checked)}。相同附件合并显示。</p>}
    <div className="ielts-source-list">{data.sources.map(s=><section key={s.id}>
      <div><strong>{s.title}</strong><small>{s.kind}{s.last_success ? ' · 上次成功 '+stamp(s.last_success) : ''}{s.error ? ' · 本次未连通' : ''}</small></div>
      <a href={s.url} target="_blank" rel="noreferrer">访问官方页面 ↗</a>
      {!!s.editions?.length && <small>{s.editions.join(' · ')}</small>}
    </section>)}</div>
    <div className="ielts-controls"><label>来源<select value={source} onChange={e=>setSource(e.target.value)}><option value="">全部来源</option>{data.sources.map(s=><option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
    <label>查找附件<input type="search" placeholder="听力、写作、matching…" value={search} onChange={e=>setSearch(e.target.value)}/></label></div>
    <ul className="ielts-attachments">{shown.map(item=><li key={item.id}>
      <div><strong>{category(item)}</strong><small lang="en">{item.title}</small></div>
      <a className="button" target="_blank" rel="noreferrer" href={item.offline ? '/api/ielts/official/'+item.id : item.url}>{item.offline ? '打开离线 '+item.format?.toUpperCase() : '打开来源'}</a>
    </li>)}</ul>{!shown.length && <p className="muted">{data.items.length ? '没有符合筛选条件的附件。' : '可直接打开上面的官方页面练习。运行资料更新后，附件会显示在这里。'}</p>}
  </>
}

export default function Ielts() {
  const [params, setParams] = useSearchParams()
  const [data,setData] = useState<Library|null>(null)
  const [error,setError] = useState('')
  const [reload,setReload] = useState(0)
  const [opening,setOpening] = useState(false)
  useEffect(()=>{
    let live = true
    api<Library>('/api/ielts/library').then(d=>{ if(live){setData(d);setError('')} }).catch(e=>{ if(live)setError(e.message) })
    return ()=>{live=false}
  },[reload])
  if(!data) return <div role="status">{error ? <>{error} <button onClick={()=>setReload(n=>n+1)}>重新加载</button></> : '正在读取雅思资料…'}</div>
  const gradedBooks = data.books.filter(b=>b.tests.some(t=>t.type==='graded'))
  const tab = ['exam','book','official'].includes(params.get('tab')||'') ? params.get('tab')! : gradedBooks.length ? 'exam' : data.books.length ? 'book' : 'official'
  const books = tab==='exam' ? gradedBooks : data.books
  const book = books.find(b=>String(b.book)===params.get('book')) || (tab==='exam' ? books.find(b=>b.tests.some(t=>t.role!=='reserved')) : undefined) || books[0]
  const tests = book ? Array.from(new Set([...(tab==='exam' ? [] : book.audio.map(p=>p.test)), ...book.tests.filter(t=>tab!=='exam'||t.type==='graded').map(t=>t.test)])).sort((a,b)=>a-b) : []
  const number = tests.includes(Number(params.get('test'))) ? Number(params.get('test')) : tests[0]
  const paper = book?.tests.find(t=>t.test===number)
  const parts = book?.audio.find(a=>a.test===number)?.parts || []
  const papers = data.books.flatMap(b=>b.tests)
  const count = (kind: string) => papers.filter(t=>t.type===kind).length
  function select(tab: string, book?: number, test?: number) {
    const next = new URLSearchParams({tab})
    if(book) next.set('book',String(book))
    if(test) next.set('test',String(test))
    setParams(next,{replace:true}); setError('')
  }
  async function begin(skill: string) {
    if(!paper || opening) return
    setOpening(true);setError('')
    try {
      const {url} = await api<{url: string}>('/api/ielts/open',{method:'POST',body:JSON.stringify({paper:paper.id,skill})})
      window.location.assign(url)
    } catch(e) {setError(e instanceof Error ? e.message : '未能启动雅思作答');setOpening(false)}
  }
  return <div className="ielts-page">
    <header className="ielts-heading"><div><h1>雅思考试</h1><p>选一套剑桥学术类试卷，练习听、读、写、说。培训类样题在「官方资料」中。</p></div>
      <div className="ielts-counts"><div><b>{count('graded')}</b>套在线作答</div><div><b>{count('paper')}</b>套原卷自测</div></div></header>
    <nav className="ielts-tabs" aria-label="雅思资料分类">{tabs.map(([v,n])=><button key={v} aria-pressed={tab===v} onClick={()=>select(v)}>{n}</button>)}</nav>
    <div className="ielts-card">
    {tab==='official' ? <Official data={data}/> : !book ? <p>这台电脑尚未接入相应的本机套卷。可打开「官方资料」练习公开样题。</p> : <>
      <div className="ielts-controls"><label>选择册次<select value={book.book} onChange={e=>select(tab,Number(e.target.value))}>{books.map(b=><option key={b.book} value={b.book}>剑桥雅思 {b.book}</option>)}</select></label>
      {!!tests.length && <label>选择套卷<select value={number} onChange={e=>select(tab,book.book,Number(e.target.value))}>{tests.map(n=><option key={n} value={n}>Test {n}{book.tests.find(t=>t.test===n)?.role==='reserved' ? ' · 预留测评' : ''}</option>)}</select></label>}</div>
      <div className="ielts-section-head"><h2>剑桥雅思 {book.book}{number ? ' · Test '+number : ''}</h2>{paper?.role==='reserved' && <span>预留测评</span>}</div>
      {book.note && <p className="ielts-note">{book.note}</p>}
      {tab==='exam' && paper ? <>
        <p>听力、阅读各 40 题，交卷后核分。写作保留两篇原稿，口语可录音或导入。</p>
        {data.engine ? <><button className="primary" disabled={opening} onClick={()=>begin('full')}><Icon name="play" size={16}/>{opening ? '正在连接…' : '按整卷作答'}</button>
        <h3>分项练习</h3><div className="ielts-links">{skills.map(([code,label])=><button key={code} disabled={opening} onClick={()=>begin(code)}>{label}</button>)}</div></> : <p className="muted">这台电脑尚未配置在线作答服务。可使用本卷的原书和录音。</p>}
        <button className="ielts-textbtn" onClick={()=>select('book',book.book,number)}>查看本卷题页、答案和录音 →</button>
      </> : <>
        <div className="ielts-links"><PaperLink book={book} label={'打开原书 · '+book.pages+' 页'}/></div>
        {paper ? <><h3>原卷题页</h3><div className="ielts-links">{skills.map(([code,label,key])=><PaperLink key={code} book={book} page={paper.sections[key]} label={label}/>)}</div>
          <details key={paper.id}><summary>核对参考答案</summary><div className="ielts-links"><PaperLink book={book} page={paper.sections.listening_key} label="听力答案"/><PaperLink book={book} page={paper.sections.reading_key} label="阅读答案"/>{paper.sections.transcript && <PaperLink book={book} page={paper.sections.transcript} label="听力原文"/>}</div></details></> :
          <p className="muted">本卷可查阅已有资料，分项题页和答案尚未完整核对。</p>}
        {!!parts.length && <><h3>本卷听力</h3><div className="ielts-audio" key={book.book+'-'+number}>{parts.map(p=><div key={p.id}><strong>Part {p.part}</strong>
          {p.format==='wma' ? <a href={urlFor(p.id)} download>下载 WMA</a> : <audio aria-label={'Part '+p.part+' 录音'} controls preload="none" src={urlFor(p.id)}/>}</div>)}</div></>}
      </>}
    </>}
    {error && <p role="alert">{error}</p>}
    </div></div>
}
