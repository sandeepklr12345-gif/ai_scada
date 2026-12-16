import type { KeyboardEvent, ReactNode } from 'react'
import type { Markers } from '../sim/equipmentSignals'
import type { EquipmentId } from '../components/plant/equipment'
import { EQUIPMENT } from './plantData'
import './plantDrawing.css'

/* The 2D plant drawing (the "drawing sheet" direction). Colour carries flow type only, and every line is also named in
   text. A bubble on a stub is an instrument tap: a circle is an instrument (a stored plant value, or a simulated one in the simulation), a hexagon a computed one, a dashed
   circle has no source. A tap with no value says NOT CONNECTED. Nothing in the drawing moves. */

export type Tap = { value: string | null; unit?: string; caption: string; kind: 'measured' | 'derived' | 'simulated' | 'none' }
export type Taps = Record<'steamPressure' | 'steamTemperature' | 'turbineSpeed' | 'forecast' | 'power' | 'feedwater' | 'vacuum' | 'waterTemperature', Tap>

const hex = (x: number, y: number, r: number): string =>
  Array.from({ length: 6 }, (_, i) => `${(x + r * Math.cos((i * Math.PI) / 3)).toFixed(1)},${(y + r * Math.sin((i * Math.PI) / 3)).toFixed(1)}`).join(' ')

function TapMark(props: { x: number; y: number; letter: string; tap: Tap; to: [number, number] }) {
  const { x, y, letter, tap, to } = props
  const dashed = tap.kind === 'none' || tap.value === null
  return (
    <g>
      <line className={`pd-stub${dashed ? ' pd-stub--dash' : ''}`} x1={x} y1={y + (to[1] > y ? 13 : -13)} x2={to[0]} y2={to[1]} />
      {tap.kind === 'derived' ? (
        <polygon className={`pd-bub pd-bub--derived${tap.value === null ? ' pd-bub--none' : ''}`} points={hex(x, y, 15)} />
      ) : (
        <circle className={`pd-bub${dashed ? ' pd-bub--none' : ''}`} cx={x} cy={y} r={13} />
      )}
      <text className={`pd-bub-t${dashed ? ' pd-bub-t--none' : ''}`} x={x} y={y}>{letter}</text>
      {tap.value === null ? (
        <text className="pd-val--none" x={x + 22} y={y - 2}>Not connected</text>
      ) : (
        <text className="pd-val" x={x + 22} y={y - 2}>
          {tap.value}
          {tap.unit ? <tspan className="pd-lab" dx="4">{tap.unit}</tspan> : null}
        </text>
      )}
      <text className="pd-lab" x={x + 22} y={y + 12}>{tap.caption}</text>
    </g>
  )
}

function Hit(props: { markers?: Markers; id: EquipmentId; selected: EquipmentId | null; onSelect: (id: EquipmentId) => void; children: ReactNode }) {
  const { id, selected, onSelect, children } = props
  const marker = props.markers?.[id]
  const onKey = (event: KeyboardEvent<SVGGElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onSelect(id)
    }
  }
  return (
    <g className="pd-hit" data-signal={marker} role="button" tabIndex={0} aria-pressed={selected === id} aria-label={`${EQUIPMENT[id].title}${marker ? ', ' + marker : ''}, show its readings`} onClick={() => onSelect(id)} onKeyDown={onKey}>
      {children}
    </g>
  )
}

export function PlantDrawing({ selected, onSelect, taps, markers }: { markers?: Markers; selected: EquipmentId | null; onSelect: (id: EquipmentId) => void; taps: Taps }) {
  const cls = (id: EquipmentId) => `pd-eq${selected === id ? ' pd-eq--sel' : ''}`
  const line = (id: EquipmentId, base: string) => `pd-line ${base}${selected === id ? ' pd-line--sel' : ''}`
  const hit = { selected, onSelect, markers }
  return (
    <svg viewBox="0 0 1000 440" role="group" aria-label="Plant drawing">
      <defs>
        {(['steam', 'feed', 'cool', 'coal', 'grid'] as const).map((k) => (
          <marker key={k} id={`pd-arrow-${k}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M1 1 9 5 1 9z" fill="context-stroke" />
          </marker>
        ))}
      </defs>

      {/* fuel and flue */}
      <Hit id="CoalHandlingSystem" {...hit}>
        <path className={cls('CoalHandlingSystem')} d="M30 140h76v62l-38 38-38-38z" />
        <text className="pd-lab" x="68" y="262" textAnchor="middle">Coal bunker</text>
      </Hit>
      <path className="pd-line pd-line--coal" d="M68 240V275H130" markerEnd="url(#pd-arrow-coal)" />
      <Hit id="CoalMill" {...hit}>
        <rect className={cls('CoalMill')} x="130" y="250" width="70" height="50" />
        <text className="pd-lab" x="165" y="318" textAnchor="middle">Mill</text>
      </Hit>
      <path className="pd-line pd-line--coal" d="M200 275H230" markerEnd="url(#pd-arrow-coal)" />
      <path className="pd-line pd-line--flue" d="M380 270H430" />
      <Hit id="Chimney" {...hit}>
        <polygon className={cls('Chimney')} points="418,150 442,150 446,270 414,270" />
        <text className="pd-lab" x="430" y="142" textAnchor="middle">Stack</text>
      </Hit>
      <text className="pd-lab" x="386" y="290">Flue gas</text>

      {/* steam path */}
      <path className={line('ProcessPipes', 'pd-line--steam')} d="M305 88V56H545V158" markerEnd="url(#pd-arrow-steam)" />
      <Hit id="ProcessPipes" {...hit}>
        <path className="pd-hit-line" d="M305 88V56H545V158" />
      </Hit>
      <text className="pd-lab" x="392" y="76">Main steam</text>
      <path className="pd-line pd-line--steam" d="M690 216V290" markerEnd="url(#pd-arrow-steam)" />
      <text className="pd-lab" x="698" y="256">Exhaust</text>

      <Hit id="BoilerSystem" {...hit}>
        <rect className={cls('BoilerSystem')} x="230" y="70" width="150" height="250" />
        <circle className="pd-eq pd-eq--static" cx="305" cy="112" r="24" />
        <text className="pd-name" x="305" y="210" textAnchor="middle">Boiler</text>
      </Hit>

      <Hit id="TurbineSystem" {...hit}>
        <polygon className={cls('TurbineSystem')} points="520,165 710,140 710,220 520,195" />
        <line className="pd-eq pd-eq--static" x1="583" y1="157" x2="583" y2="203" />
        <line className="pd-eq pd-eq--static" x1="646" y1="148" x2="646" y2="212" />
        <text className="pd-lab" x="551" y="184" textAnchor="middle">Hp</text>
        <text className="pd-lab" x="614" y="184" textAnchor="middle">Ip</text>
        <text className="pd-lab" x="678" y="184" textAnchor="middle">Lp</text>
        <text className="pd-name" x="585" y="242" textAnchor="middle">Turbine</text>
      </Hit>

      <line className="pd-shaft" x1="710" y1="180" x2="756" y2="180" />

      <Hit id="Generator" {...hit}>
        <circle className={cls('Generator')} cx="800" cy="180" r="44" />
        <text className="pd-bub-t" x="800" y="180" style={{ fontSize: 22 }}>G</text>
        <text className="pd-name" x="800" y="246" textAnchor="middle">Generator</text>
      </Hit>
      <path className="pd-line pd-line--grid" d="M844 180H866" />
      <Hit id="StepUpTransformer" {...hit}>
        <circle className={cls('StepUpTransformer')} cx="881" cy="180" r="15" />
        <circle className={cls('StepUpTransformer')} cx="901" cy="180" r="15" />
        <circle className={cls('StepUpTransformer')} cx="881" cy="180" r="15" style={{ fill: 'none' }} />
        <text className="pd-lab" x="891" y="152" textAnchor="middle">Step-up transformer</text>
      </Hit>
      <path className="pd-line pd-line--grid" d="M916 180H975" markerEnd="url(#pd-arrow-grid)" />
      <text className="pd-lab" x="948" y="172" textAnchor="middle">To grid</text>

      <Hit id="CondenserSystem" {...hit}>
        <rect className={cls('CondenserSystem')} x="620" y="290" width="140" height="60" />
        <text className="pd-name" x="690" y="324" textAnchor="middle">Condenser</text>
      </Hit>

      {/* feedwater loop */}
      <path className={line('FeedwaterSystem', 'pd-line--feed')} d="M640 350V396H305V320" markerEnd="url(#pd-arrow-feed)" />
      <Hit id="FeedwaterSystem" {...hit}>
        <path className="pd-hit-line" d="M640 350V396H305V320" />
      </Hit>
      <Hit id="FeedwaterPump" {...hit}>
        <circle className={cls('FeedwaterPump')} cx="470" cy="396" r="14" />
        <path className="pd-eq pd-eq--static" d="M463 389 479 396 463 403z" />
        <text className="pd-lab" x="470" y="418" textAnchor="middle">Feed pump</text>
      </Hit>
      <text className="pd-lab" x="330" y="388">Feedwater</text>

      {/* cooling loop */}
      <path className="pd-line pd-line--cool" d="M760 305H858" markerEnd="url(#pd-arrow-cool)" />
      <path className="pd-line pd-line--cool" d="M868 345H760" markerEnd="url(#pd-arrow-cool)" />
      <Hit id="CoolingSystem" {...hit}>
        <polygon className={cls('CoolingSystem')} points="856,290 954,290 936,372 874,372" />
        <text className="pd-lab" x="905" y="392" textAnchor="middle">Cooling tower</text>
      </Hit>
      <text className="pd-lab" x="772" y="298">Cooling water</text>

      {/* instruments */}
      <TapMark x={360} y={20} letter="P" tap={taps.steamPressure} to={[360, 56]} />
      <TapMark x={500} y={20} letter="T" tap={taps.steamTemperature} to={[500, 56]} />
      <TapMark x={620} y={98} letter="S" tap={taps.turbineSpeed} to={[620, 152]} />
      <TapMark x={800} y={40} letter="J" tap={taps.forecast} to={[800, 83]} />
      <TapMark x={800} y={96} letter="J" tap={taps.power} to={[800, 136]} />
      <TapMark x={380} y={336} letter="F" tap={taps.feedwater} to={[380, 396]} />
      <TapMark x={670} y={374} letter="P" tap={taps.vacuum} to={[670, 350]} />
      <TapMark x={872} y={238} letter="T" tap={taps.waterTemperature} to={[878, 290]} />
    </svg>
  )
}
