import { useState } from 'react'
import { Section } from './WorkspaceUI'

export default function FetalDopplerTools() {
  const [peak, setPeak] = useState('')
  const [end, setEnd] = useState('')
  const [mean, setMean] = useState('')
  const [times, setTimes] = useState({ contraction: '', relaxation: '', ejection: '' })
  const intervals = Object.values(times).map((value) => value === '' ? NaN : Number(value))
  const mpi = intervals.every((value) => Number.isFinite(value) && value > 0)
    ? (intervals[0] + intervals[1]) / intervals[2]
    : null
  const [a, b, c] = [peak, end, mean].map((value) => value === '' ? NaN : Number(value))
  const ri = Number.isFinite(a) && a > 0 && Number.isFinite(b) && b <= a ? (a - b) / a : null
  const pi = Number.isFinite(c) && c > 0 && ri !== null ? (a - b) / c : null
  return <Section title="Doppler indices">
    <p className="mb-2 text-sm">Enter values from the same calibrated spectral Doppler trace. Use one direction convention and consistent units.</p>
    <div className="grid gap-2 sm:grid-cols-3">
      <label className="field-label">Peak systolic velocity (cm/s)<input className="field-control" type="number" step="any" value={peak} onChange={(e) => setPeak(e.target.value)} /></label>
      <label className="field-label">End diastolic velocity (cm/s)<input className="field-control" type="number" step="any" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      <label className="field-label">Time averaged maximum velocity (cm/s)<input className="field-control" type="number" step="any" value={mean} onChange={(e) => setMean(e.target.value)} /></label>
    </div>
    {ri !== null && <p role="status" className="mt-2 text-sm">RI {ri.toFixed(3)}{pi !== null && ` · PI ${pi.toFixed(3)}`} · manual input · requires clinician verification</p>}
    <details className="mt-3">
      <summary>Myocardial performance index</summary>
      <p className="text-sm">Use matched intervals measured from a calibrated Doppler acquisition.</p>
      <div className="grid gap-2 sm:grid-cols-3">
        {Object.entries({ contraction: 'Isovolumetric contraction (ms)', relaxation: 'Isovolumetric relaxation (ms)', ejection: 'Ejection time (ms)' }).map(([key, label]) =>
          <label className="field-label" key={key}>{label}<input className="field-control" type="number" step="any" min="0" value={times[key]} onChange={(event) => setTimes({ ...times, [key]: event.target.value })} /></label>)}
      </div>
      {mpi != null && <p role="status">MPI {mpi.toFixed(3)} · manual timing · requires clinician verification</p>}
    </details>
  </Section>
}
