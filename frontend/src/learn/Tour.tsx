import { useEffect, useRef, useState } from 'react'
import type { EquipmentId } from '../components/plant/equipment'
import { useReducedMotion } from '../views/environment'
import { termFor } from './glossary'

const steps: { title: string; machine: EquipmentId; question: string; explanation: string; task: string }[] = [
  { title: 'Overview', machine: 'Generator', question: 'Where does the electricity go?',
    explanation: 'The generator supplies the plant itself and sends the rest towards the grid. Net export is measured at the plant boundary.',
    task: 'Find generator output and compare it with net export above.' },
  { title: 'Boiler', machine: 'BoilerSystem', question: 'How does water become steam?',
    explanation: 'Heat from burning fuel turns water into high-pressure steam. The pipes carry it to the turbine.',
    task: 'Find steam temperature and pressure.' },
  { title: 'Turbine', machine: 'TurbineSystem', question: 'What makes the shaft turn?',
    explanation: 'Expanding steam pushes rows of blades. The shaft carries that rotation to the generator.',
    task: 'Check how many revolutions the shaft makes each minute.' },
  { title: 'Generator', machine: 'Generator', question: 'How does motion become electricity?',
    explanation: 'The spinning magnetic field induces voltage in the windings. The generator’s output is measured in megawatts.',
    task: 'Compare measured power with the load target.' },
  { title: 'Transformer', machine: 'StepUpTransformer', question: 'Why raise the voltage?',
    explanation: 'The same power can travel at lower current, reducing heating in the lines. Oil and fans carry heat away from the transformer.',
    task: 'Check the winding temperature and running coolers.' },
  { title: 'Grid delivery', machine: 'StepUpTransformer', question: 'How does power reach customers?',
    explanation: 'Transmission lines carry power to a substation. It lowers voltage for distribution to industrial, residential and commercial customers.',
    task: 'Compare local demand and grid losses above. The wider grid can take surplus power.' },
  { title: 'AI monitoring', machine: 'Generator', question: 'Who makes the decisions?',
    explanation: 'Forecasts estimate future readings. When a model has no passing test, persistence carries the last observation forward. Only an authorised person can act.',
    task: 'Find the forecast source or the reason it is unavailable.' },
]

const key = 'ai-scada-tour-v1'
type Progress = { step: number | null; dismissed: boolean }
function readProgress(): Progress {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null')
    return { step: Number.isInteger(saved?.step) && saved.step >= 0 && saved.step < steps.length ? saved.step : null,
      dismissed: saved?.dismissed === true }
  } catch { return { step: null, dismissed: false } }
}

type Props = { inspecting: boolean; urgent: boolean; point: (id: EquipmentId) => void; inspect: (id: EquipmentId, opener: HTMLButtonElement) => void }

export function Tour({ inspecting, urgent, point, inspect }: Props) {
  const [progress, save] = useState(readProgress)
  const [active, setActive] = useState(false)
  const [auto, play] = useState(false)
  const reduced = useReducedMotion()
  const index = progress.step ?? 0
  const step = steps[index]
  const last = index === steps.length - 1
  const startButton = useRef<HTMLButtonElement>(null)
  const nextButton = useRef<HTMLButtonElement>(null)
  const wasActive = useRef(false)
  useEffect(() => {
    if (active !== wasActive.current) (active ? nextButton : startButton).current?.focus()
    wasActive.current = active
  }, [active])
  const paused = inspecting || urgent || reduced
  useEffect(() => {
    try { localStorage.setItem(key, JSON.stringify(progress)) } catch { /* session only */ }
  }, [progress])
  function show(i: number) {
    setActive(true)
    save({ step: i, dismissed: true })
    point(steps[i].machine)
    if (i === steps.length - 1) play(false)
  }
  function leave(finished: boolean) {
    play(false)
    setActive(false)
    save({ step: finished ? null : index, dismissed: true })
  }
  // Ref-backed navigation keeps fresh telemetry renders from restarting the delay.
  const advance = useRef(() => {})
  useEffect(() => { advance.current = () => show(index + 1) })
  useEffect(() => {
    if (!auto || paused || last || document.hidden) return
    const timer = window.setTimeout(() => advance.current(), 12000)
    const hide = () => { if (document.hidden) play(false) }
    document.addEventListener('visibilitychange', hide)
    return () => { window.clearTimeout(timer); document.removeEventListener('visibilitychange', hide) }
  }, [auto, index, paused, last])
  if (auto && paused) play(false)
  return <div className="lesson-tour">
    {!active ? <>
      {!progress.dismissed && <span>Select a machine or follow the tour.</span>}
      <button ref={startButton} type="button" className="dx-btn" onClick={() => show(index)}>
        {progress.step === null ? 'Start tour' : 'Resume tour'}
      </button>
      {!progress.dismissed && <button type="button" className="dx-link" onClick={() => save({ ...progress, dismissed: true })}>Dismiss</button>}
    </> : <>
      <div className="lesson-copy" aria-live="polite">
        <span className="dx-small">Step {index + 1} of {steps.length} · {step.title}</span>
        <h3 className="dx-h3">{step.question}</h3>
        <p>{step.explanation}</p>
        <p className="dx-small">{step.task}</p>
      </div>
      <div className="lesson-actions">
        <button type="button" className="dx-btn" disabled={index === 0} onClick={() => show(index - 1)}>Previous</button>
        <button ref={nextButton} type="button" className="dx-btn dx-btn--main" onClick={() => last ? leave(true) : show(index + 1)}>{last ? 'Finish tour' : 'Next'}</button>
        <button type="button" className="dx-btn" onClick={event => { play(false); inspect(step.machine, event.currentTarget) }}>Inspect {termFor(step.machine).title}</button>
        {index === 5 && <a className="dx-link" href="#/grid">Follow delivery</a>}
        {last && <a className="dx-link" href="#/sim-forecast">Review forecasts</a>}
        {!last && <button type="button" className="dx-btn" disabled={paused} aria-pressed={auto} onClick={() => play(!auto)}>
          {auto ? 'Pause tour' : 'Autoplay'}
        </button>}
        <button type="button" className="dx-link" onClick={() => leave(false)}>Exit tour</button>
        {paused && !last && <span className="dx-small">{urgent ? 'Review the critical alert before autoplay.' :
          reduced ? 'Autoplay is off for reduced motion.' : 'Close inspection to enable autoplay.'}</span>}
      </div>
    </>}
  </div>
}
