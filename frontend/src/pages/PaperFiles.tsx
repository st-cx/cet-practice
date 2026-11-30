import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { printMaterials } from '../api'
import { examOf, EXAM_NAME, paperTitle } from '../exam'
import '../paperFiles.css'

function Grid({ first, last, multipleChoice }: { first: number, last: number, multipleChoice?: boolean }) {
  return <ol className="sheet-grid" start={first}>{Array.from({ length: last - first + 1 }, (_, index) =>
    <li key={first + index}><b>{first + index}</b>{multipleChoice ?
      <span className="sheet-letters">{['A', 'B', 'C', 'D'].map(letter => <span key={letter}>{letter}</span>)}</span>
      : <span className="sheet-blank"/>}</li>)}</ol>
}

function WritingLines({ count }: { count: number }) {
  return <div className="sheet-writing" aria-hidden="true">{Array.from({length:count}, (_, index) => <div key={index}/>)}</div>
}

function SheetHeader({ exam, title, number }: { exam: string, title: string, number: number }) {
  return <header className="sheet-header">
    <small>打印或平板手写 · 练习用</small>
    <h1>{exam}答题纸 {number}</h1>
    <p>{title}</p>
    <div className="sheet-fields"><span>姓名 <i/></span><span>日期 <i/></span></div>
  </header>
}

export default function PaperFiles() {
  const { key = '' } = useParams()
  const [result, setResult] = useState<any>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    setError('')
    setResult(null)
    printMaterials(key).then(data => { if (alive) setResult(data) }).catch(e => { if (alive) setError(e.message) })
    return () => { alive = false }
  }, [key])

  if (!result) return <section className="card mock-loading"><h1>原卷与答题纸</h1>
    <p>{error || '正在读取本机试卷…'}</p><Link to="/">返回试卷库</Link></section>

  const exam = EXAM_NAME[examOf(result.paper)]
  const title = paperTitle(result.paper)
  return <div className="paper-files">
    <section className="card paper-files-toolbar no-print">
      <Link to="/">试卷库</Link><h1>{exam} {title} · 原卷与答题纸</h1>
      <div className="paper-files-actions">
        {result.pdf_url && <a className="button primary" href={result.pdf_url} target="_blank" rel="noreferrer">打开原卷 PDF</a>}
        {result.pdf_url && <a className="button" href={result.pdf_url} download>下载原卷</a>}
        <button type="button" onClick={() => window.print()}>打印或另存答题纸</button>
      </div>
      {!result.pdf_url && <p>这套卷暂未接入本机原卷，下面的答题纸仍可打印。</p>}
    </section>
    <article className="cet-sheet" aria-label="答题纸一">
      <SheetHeader exam={exam} title={title} number={1}/>
      <h2>写作</h2><WritingLines count={15}/>
      <h2>听力 · 1–25 题</h2>
      <div className="sheet-columns"><Grid first={1} last={9} multipleChoice/><Grid first={10} last={17} multipleChoice/><Grid first={18} last={25} multipleChoice/></div>
      <footer>答题纸 1 / 2</footer>
    </article>
    <article className="cet-sheet" aria-label="答题纸二">
      <SheetHeader exam={exam} title={title} number={2}/>
      <div className="sheet-columns">
        <div><h2>选词填空</h2><Grid first={26} last={35}/></div>
        <div><h2>长篇阅读</h2><Grid first={36} last={45}/></div>
        <div><h2>仔细阅读</h2><Grid first={46} last={55} multipleChoice/></div>
      </div>
      <h2>翻译</h2><WritingLines count={15}/>
      <footer>答题纸 2 / 2</footer>
    </article>
  </div>
}
