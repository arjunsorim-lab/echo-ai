import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

export default function FetalSpectralTrace({ image, metadata, onResult }) {
  const [points, setPoints] = useState([])
  const [trace, setTrace] = useState(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  if (!metadata?.spectral_regions?.length) return null
  const { width, height } = metadata

  function mark(event) {
    if (busy || points.length >= 300) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const point = [
      Math.floor((event.clientX - bounds.left) * width / bounds.width),
      Math.floor((event.clientY - bounds.top) * height / bounds.height),
    ]
    setPoints([...points, point])
    setTrace(null)
  }

  async function calculate() {
    setMessage('')
    setBusy(true)
    try {
      const result = (await workspaceService.traceFetalDoppler(image.id, points)).data
      setTrace(result)
      onResult?.(result)
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Waveform calculation failed.')
    } finally {
      setBusy(false)
    }
  }

  let plot = ''
  if (trace) {
    const first = trace.samples[0][0]
    const duration = trace.samples.at(-1)[0] - first
    const maximum = Math.max(...trace.samples.map(([, v]) => v), 0)
    const minimum = Math.min(...trace.samples.map(([, v]) => v), 0)
    const span = maximum - minimum || 1
    plot = trace.samples.map(([t, v]) => `${(t-first)*300/duration},${(maximum-v)*100/span}`).join(' ')
  }

  return <Section title="Calibrated spectral Doppler trace">
    <p className="mb-2 text-sm">Trace one complete envelope in time order, ending at end diastole. Sampling accuracy depends on landmark placement.</p>
    <div className="relative inline-block max-w-full">
      <img src={image.url} alt="Spectral Doppler trace for manual annotation" onClick={mark} className="block max-h-96 max-w-full cursor-crosshair" />
      <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
        <polyline points={points.map((point) => point.join(',')).join(' ')} fill="none" stroke="#2dd4bf" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
    <div className="flex gap-2">
      <button type="button" className="secondary-button" disabled={busy} onClick={() => { setPoints([]); setTrace(null); setMessage('') }}>Clear trace</button>
      <button type="button" className="primary-button" disabled={busy || points.length < 3} onClick={calculate}>Calculate waveform</button>
    </div>
    {message && <p role="alert">{message}</p>}
    {trace && <div className="mt-3 space-y-2 text-sm">
      <svg className="h-32 w-full max-w-lg border" viewBox="0 0 300 100" preserveAspectRatio="none" role="img" aria-label="Calibrated waveform showing velocity over time">
        <polyline points={plot} fill="none" stroke="#0f766e" vectorEffect="non-scaling-stroke" />
      </svg>
      <p>Peak sampled {trace.peak_sampled_velocity.toFixed(2)} cm/s · Last sample {trace.terminal_sample_velocity.toFixed(2)} cm/s</p>
      <p>Candidate RI {trace.ri_candidate?.toFixed(3) ?? 'unavailable'} · Candidate PI {trace.pi_candidate?.toFixed(3) ?? 'unavailable'}</p>
      <p>{trace.source} · Requires clinician verification</p>
    </div>}
  </Section>
}
