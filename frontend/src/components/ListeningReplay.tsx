import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { listeningTiming, startListeningAlignment } from '../api'
import cet4Cues from '../cet4ListeningCues.json'
import cet6Cues from '../cet6ListeningCues.json'
import type { ListeningCueSet } from './AudioPlayer'
import MaterialPanel from './MaterialPanel'
import RecallRound from './RecallRound'
import SentenceDictation from './SentenceDictation'

type Sentence = { text: string, speaker: string, start: number | null, end: number | null }
type Timing = { audio_url: string | null, sentences: Sentence[] | null, can_align: boolean, job: string | null }
const cues: Record<string, ListeningCueSet> = { ...cet4Cues, ...cet6Cues }

function timeText(value: number) {
  const second = Math.floor(value)
  return `${Math.floor(second / 60)}:${(second % 60).toString().padStart(2, '0')}`
}

export default function ListeningReplay({ paperKey, number, material, studyPage = false }: {
  paperKey: string; number: number; material: any; studyPage?: boolean
}) {
  const [timing, setTiming] = useState<Timing | null>(null)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [loop, setLoop] = useState(false)
  const [active, setActive] = useState<number | null>(null)
  const [starting, setStarting] = useState(false)
  const [checking, setChecking] = useState(false)
  const [dictating, setDictating] = useState(studyPage)
  const audioRef = useRef<HTMLAudioElement>(null)
  const clip = useRef<{ start: number, end: number } | null>(null)
  const request = useRef(0)
  const cue = cues[paperKey]?.cues.find(item => item.from <= number && number <= item.to)

  const load = useCallback(async () => {
    const generation = ++request.current
    try {
      const next = await listeningTiming(paperKey, number)
      if (generation === request.current) { setTiming(next); setError('') }
    } catch (e) {
      if (generation === request.current) { setReady(false); setTiming(null); setError((e as Error).message) }
    } finally { if (generation === request.current) setChecking(false) }
  }, [number, paperKey])

  useEffect(() => {
    void load()
    const onVisibility = () => {
      if (document.visibilityState === 'visible') { setChecking(true); void load() }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => { request.current += 1; document.removeEventListener('visibilitychange', onVisibility) }
  }, [load])

  useEffect(() => {
    const audio = audioRef.current
    return () => { audio?.pause() }
  }, [timing?.audio_url])

  useEffect(() => {
    if (timing?.job !== 'running') return
    const timer = window.setInterval(() => void load(), 2000)
    return () => window.clearInterval(timer)
  }, [load, timing?.job])

  useEffect(() => {
    if (active === null) return
    const timer = window.setInterval(() => {
      const audio = audioRef.current
      const target = clip.current
      if (!audio || !target || audio.paused || audio.currentTime < target.end) return
      if (loop) audio.currentTime = target.start
      else { audio.pause(); clip.current = null; setActive(null) }
    }, 40)
    return () => window.clearInterval(timer)
  }, [active, loop])

  async function play(start: number, end?: number, index?: number) {
    const audio = audioRef.current
    if (!audio || !ready || start >= audio.duration) return
    clip.current = end === undefined ? null : { start, end: Math.min(end, audio.duration) }
    setActive(index ?? null)
    audio.currentTime = start
    try { await audio.play() }
    catch (e) { if ((e as Error).name !== 'AbortError') setError('播放失败。可重试或使用播放器。') }
  }

  function stop() {
    audioRef.current?.pause()
    clip.current = null
    setActive(null)
  }

  async function align() {
    setStarting(true)
    setError('')
    try {
      await startListeningAlignment(paperKey)
      await load()
    } catch (e) { setError((e as Error).message) }
    finally { setStarting(false) }
  }

  const lines = timing?.sentences || []
  const aligned = lines.flatMap((line, index) =>
    line.start !== null && line.end !== null && line.start >= 0 && line.end > line.start && /[a-z]/i.test(line.text)
      ? [{ index, text: line.text, start: line.start, end: line.end }] : [])
  const matched = aligned.length
  const blind = !!(studyPage && dictating && timing?.audio_url && matched)
  return <section className="card material-card listening-replay" aria-label="逐句回听" hidden={checking}>
    <h3>逐句回听</h3>
    {timing?.audio_url && <>
      <audio ref={audioRef} src={timing.audio_url} preload="metadata" controls aria-label="错题回听播放器"
        onLoadedMetadata={() => setReady(true)} onEnded={() => { setActive(null); clip.current = null }}
        onError={() => { setReady(false); setError('本地音频读取失败') }}/>
      <div className="replay-tools">
        {cue && !blind && <button disabled={!ready} onClick={() => void play(cue.start)}>{cue.estimated ? '跳到篇目附近' : '从本篇开头播放'}</button>}
        {matched > 0 && <label><input type="checkbox" checked={loop} onChange={event => setLoop(event.target.checked)}/>循环当前句</label>}
        {studyPage && matched > 0 && <button onClick={() => { stop(); setDictating(!dictating) }}>{blind ? '切换到原文回听' : '开始逐句听写'}</button>}
        {!studyPage && matched > 0 && <Link className="button" to={`/listening/${encodeURIComponent(paperKey)}?number=${number}`}>开始逐句听写</Link>}
      </div>
    </>}
    {error && <p role="alert">{error} {!timing && <button onClick={() => void load()}>重新读取听力</button>}</p>}
    {!timing && !error && <p role="status">正在读取听力位置…</p>}
    {timing && !timing.audio_url && <p className="muted">本机暂未收录这套卷的音频。</p>}
    {timing?.job === 'running' && <p role="status">正在后台对齐这套卷。你可以继续做题，稍后回来查看。</p>}
    {timing?.job === 'failed' && <p role="alert">离线对齐失败，可重试或先按篇回听。</p>}
    {matched > 0 && <p className="muted small">第 {number} 题所在的篇目。{matched}/{lines.length} 句可定位，位置由本地录音与原文自动对齐。</p>}
    {blind ? <section className="recall-panel" aria-label="逐句听写">
      <h3>逐句听写</h3>
      <RecallRound items={aligned} unit="句" retryLabel="重练错句">{(line, finish, last) =>
        <SentenceDictation text={line.text} ready={ready} play={() => void play(line.start, line.end, line.index)}
          finish={outcome => { stop(); finish(outcome) }} last={last}/>}
      </RecallRound>
    </section> : <ol className="replay-sentences">{lines.map((line, index) => <li key={index} className={active === index ? 'active' : ''}>
      <span lang="en">{line.speaker && <b>{line.speaker}{' '}</b>}{line.text}</span>
      {line.start !== null && line.end !== null ? <button className="ghost sm" type="button" disabled={!ready}
        aria-label={`播放第 ${index + 1} 句，${timeText(line.start)}`} aria-pressed={active === index}
        onClick={() => void play(line.start!, line.end!, index)}>{timeText(line.start)} 播放</button>
        : <small className="muted">位置待核对</small>}
    </li>)}</ol>}
    {timing?.audio_url && matched === 0 && timing.job !== 'running' && <p className="muted">本篇的句级位置尚未对齐，可先用播放器按篇回听。</p>}
    {timing?.can_align && matched === 0 && timing.job !== 'running' && timing.job !== 'finished' &&
      <button type="button" onClick={() => void align()} disabled={starting}>生成这套卷的逐句位置</button>}
    {timing && !blind && <details className="replay-transcript" open={matched === 0 && !studyPage}>
      <summary>录音原文与译文</summary>
      <MaterialPanel section="listening" mat={material} selectedBlank={null} onBlankClick={() => {}} wordAnswer={{}} disabled showTranscript/>
    </details>}
  </section>
}
