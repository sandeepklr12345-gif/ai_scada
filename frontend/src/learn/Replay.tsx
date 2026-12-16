import { useEffect, useState } from 'react'
import { useReducedMotion } from '../views/environment'
import { linePath } from '../views/chart'
import { DemoScene } from './DemoScene'
import { chapters, chapterAt, lessons, metrics, observation, reading, recordings } from './lessons'
import type { Scenario, Frame, Metric } from './lessons'
import type { EquipmentId } from '../components/plant/equipment'
import './replay.css'

const minuteClock = (s: number) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0')
const display = (value: number | null, unit: string) => value === null ? 'Unavailable' : value + (unit ? ' ' + unit : '')

function Trace({ frames, metric, end }: { frames: Frame[]; metric: Metric; end: number }) {
  const [title, unit] = metrics[metric]
  const samples = frames.slice(0, end + 1)
  const values = samples.map(f => reading(f, metric))
  const known = values.filter((v): v is number => v !== null)
  const low = Math.min(...known)
  const high = Math.max(...known)
  const span = Math.max(high - low, 1)
  const x = (i: number) => 12 + 496 * i / (frames.length - 1)
  const y = (v: number) => 90 - 72 * (v - low) / span
  return <section className="lesson-trace" aria-label={title + ' history'}>
    <div className="lesson-actions"><strong>{title}</strong>
      <span className="dx-small">{known.length ? display(low, unit) + ' to ' + display(high, unit) : 'No verified readings'}</span>
    </div>
    <svg viewBox="0 0 520 116" role="img" aria-label={title + ' through sample ' + samples[end].t + ' seconds. Gaps indicate unavailable readings.'}>
      <path d="M12 14H508M12 52H508M12 90H508" className="lesson-grid" />
      <path d={linePath(values, x, y)} className="lesson-line" />
      {values.map((v, i) => v === null ? <path key={i} d={'M' + x(i) + ' 90v-7'} className="lesson-gap" />
        : <circle key={i} cx={x(i)} cy={y(v)} r={i === end ? 4 : 2} />)}
      <text x="12" y="111">0 s</text><text x="508" y="111" textAnchor="end">{frames[frames.length - 1].t} s</text>
    </svg>
    {values.includes(null) && <p className="dx-small">Gaps mark samples withheld while the meter was stale.</p>}
    <details>
      <summary>Recorded samples</summary>
      <div className="lesson-table" role="region" tabIndex={0} aria-label="Sample table">
        <table><thead><tr><th scope="col">Plant time</th><th scope="col">{title}</th></tr></thead>
          <tbody>{samples.map((sample, i) => <tr key={sample.t}><th scope="row">{sample.t} s</th><td>{display(values[i], unit)}</td></tr>)}</tbody>
        </table>
      </div>
    </details>
  </section>
}

function Player({ scenario, demo }: { scenario: Scenario; demo: boolean }) {
  const run = recordings[scenario]
  const lesson = lessons[scenario]
  const duration = demo ? 150 : run.frames.length - 1
  const [second, setSecond] = useState(0)
  const [playing, play] = useState(false)
  const [selected, choose] = useState<Metric>(lesson.fields[0])
  const [manual, inspect] = useState<EquipmentId | null>(null)
  const [resetCount, reset] = useState(0)
  const [choice, respond] = useState<number | null>(null)
  const reduced = useReducedMotion()
  const end = second === duration
  const index = demo ? Math.floor(second / run.interval) : second
  const frame: Frame = run.frames[index]
  const chapter = chapterAt(second)
  const note = observation(frame)
  const started = index >= run.start
  const recovered = run.restore !== null && index >= run.restore
  const fields: Metric[] = demo && second < 55 ? ['exportMW', 'demand', 'gridLoss'] : lesson.fields
  const metric = fields.includes(selected) ? selected : fields[0]
  const alarm = frame.first || frame.gridTrip || frame.alarms.length > 0
  useEffect(() => {
    if (!playing || end) return
    const stop = () => { if (document.hidden) play(false) }
    const timer = window.setInterval(() => {
      if (document.hidden) play(false)
      else setSecond(time => Math.min(time + 1, duration))
    }, 1000)
    document.addEventListener('visibilitychange', stop)
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', stop) }
  }, [playing, end, duration])
  if (end && playing) play(false)
  function seek(time: number) {
    play(false)
    if (time === 0) reset(value => value + 1)
    setSecond(time)
    respond(null)
    inspect(null)
    if (time === 0) choose(lesson.fields[0])
  }
  return <>
    <div className="lesson-heading">
      <h2 className="dx-h1">{demo ? 'From steam to the grid' : lesson.name}</h2>
      <span className="dx-small">{demo ? '2 min 30 s' : '30 s exercise'} · {run.interval} s between recorded samples</span>
    </div>
    {demo && <div className="lesson-actions" role="group" aria-label="Demo chapters">
      {chapters.map(item => <button type="button" key={item.at} className="dx-btn" aria-pressed={chapter === item}
        onClick={() => seek(item.at)}>{minuteClock(item.at)} {item.title}</button>)}
    </div>}
    <div className="lesson-player">
      <button type="button" className="dx-btn dx-btn--main" onClick={() => {
        if (end) seek(0)
        if (!playing) inspect(null)
        play(!playing)
      }}>{playing ? 'Pause' : end ? 'Play again' : 'Play'}</button>
      <button type="button" className="dx-btn" onClick={() => seek(0)}>{demo ? 'Restart' : 'Reset'}</button>
      <label className="lesson-scrub"><span className="dx-sr">Replay position</span>
        <input type="range" min={0} max={duration} value={second} aria-valuetext={minuteClock(second)}
          onChange={event => seek(Number(event.target.value))} /></label>
      <span className="dx-value-sm">{minuteClock(second)} / {minuteClock(duration)}</span>
    </div>
    {!demo && <div className="lesson-actions">
      <button type="button" className="dx-link" onClick={() => seek(run.start)}>Jump to event</button>
      <button type="button" className="dx-link" onClick={() => seek(duration)}>Review outcome</button>
    </div>}
    <div className="lesson-narrative">
      <h3 className="dx-h3" aria-live="polite">{demo ? chapter.title : lesson.question}</h3>
      <p>{demo ? chapter.text : started ? lesson.event : 'Baseline. ' + lesson.watch}</p>
      {!demo && started && <p>{lesson.watch}</p>}
      {demo && chapter.at === 85 && <p className="dx-small">Recorded evidence and a deterministic freshness rule. No model command or live recommendation.</p>}
      {recovered && !demo && <p>{scenario === 'line' ? 'Both circuits are available again.' : 'The meter has resumed updating.'}</p>}
    </div>
    <div className="lesson-readings" role="group" aria-label="Recorded readings">
      {fields.map(id => <button type="button" key={id} aria-pressed={metric === id} onClick={() => choose(id)}>
        <span>{metrics[id][0]}</span><strong>{display(reading(frame, id), metrics[id][1])}</strong>
      </button>)}
      <div><span>Plant state</span><strong>{frame.state === 'TRIPPED' ? 'Tripped' : 'Running'}</strong></div>
    </div>
    <div className="lesson-evidence" data-notice={alarm ? 'warning' : undefined}>
      <span className="dx-small">Recorded at {frame.t} s</span>
      {note && <span>{note}</span>}
      {frame.alarms.map(text => <span key={text}>Recorded warning · {text}</span>)}
    </div>
    <div className="lesson-content">
      {demo && <DemoScene frame={recordings.meter.frames[index]} playing={playing && !reduced} second={second}
        manual={manual} onInspect={id => { play(false); inspect(id) }} />}
      <Trace key={resetCount} frames={run.frames} metric={metric} end={index} />
      {!demo && <section className="lesson-check">
        <h3 className="dx-h3">Check your understanding</h3>
        {!end ? <p>Play through the recording or review the outcome to answer.</p> : <>
          <p>{lesson.question}</p>
          {lesson.choices.map((text, i) => <button key={text} type="button" className="dx-btn" aria-pressed={choice === i}
            onClick={() => respond(i)}>{text}</button>)}
          {choice !== null && <p role="status"><strong>{choice === lesson.correct ? 'Correct.' : 'Review the evidence.'}</strong> {lesson.outcome}</p>}
        </>}
      </section>}
    </div>
    <p className="dx-small">Isolated simulator recording · Run <code>{run.run}</code> · Seed {run.seed}</p>
  </>
}

export function Replay({ mode }: { mode: 'practice' | 'demo' }) {
  const [scenario, setScenario] = useState<Scenario>('demand')
  return <div className="dx-main lesson-replay">
    {mode === 'practice' && <div className="lesson-actions" role="group" aria-label="Practice scenarios">
      {(Object.keys(lessons) as Scenario[]).map(id => <button key={id} className="dx-btn" type="button"
        aria-pressed={scenario === id} onClick={() => setScenario(id)}>{lessons[id].name}</button>)}
    </div>}
    <Player key={mode + scenario} scenario={mode === 'demo' ? 'meter' : scenario} demo={mode === 'demo'} />
  </div>
}
