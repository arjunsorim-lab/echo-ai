import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

export default function FetalContours({ image, metadata }) {
  const [target, setTarget] = useState('heart')
  const [contours, setContours] = useState({ heart: [], thorax: [] })
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [token, setToken] = useState('')
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  if (!metadata?.spatial_regions?.length) return null

  function addPoint(event) {
    if (busy) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const point = [
      Math.min(metadata.width - 1, Math.floor((event.clientX - bounds.left) * metadata.width / bounds.width)),
      Math.min(metadata.height - 1, Math.floor((event.clientY - bounds.top) * metadata.height / bounds.height)),
    ]
    setContours((current) => ({ ...current, [target]: [...current[target], point] }))
    setResult(null)
  }

  async function calculate(persist = false) {
    setBusy(true)
    setSaved(false)
    setError('')
    setResult(null)
    try {
      setResult((await workspaceService.measureFetalContours(image.id, contours, persist ? token : undefined)).data)
      setSaved(persist)
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not measure these contours.')
    } finally {
      setBusy(false)
    }
  }

  return <Section title="Cardiac and thoracic contours">
    <p className="mb-2 text-sm">Trace each boundary in order using points on the same calibrated DICOM frame.</p>
    <label className="field-label">Boundary<select className="field-control" value={target} onChange={(event) => setTarget(event.target.value)}>
      <option value="heart">Heart</option><option value="thorax">Thorax</option>
    </select></label>
    <div className="relative inline-block max-w-full">
      <img src={image.url} alt="Ultrasound for manual contour tracing" onClick={addPoint} className="block max-h-96 max-w-full cursor-crosshair" />
      <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${metadata.width} ${metadata.height}`} preserveAspectRatio="none">
        {Object.entries(contours).map(([key, points]) => <polygon key={key} points={points.map((point) => point.join(',')).join(' ')} fill="none" stroke={key === 'heart' ? '#2dd4bf' : '#fbbf24'} strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
      </svg>
    </div>
    <div className="flex gap-2">
      <button type="button" className="secondary-button" disabled={busy} onClick={() => { setContours({ ...contours, [target]: [] }); setResult(null) }}>Clear boundary</button>
      <button type="button" className="primary-button" disabled={busy || contours.heart.length < 3 || contours.thorax.length < 3} onClick={() => calculate()}>Calculate areas</button>
    </div>
    {result && <p role="status" className="text-sm">Cardiac area {result.heart_mm2.toFixed(2)} mm² · Thoracic area {result.thorax_mm2.toFixed(2)} mm² · Area ratio {(100 * result.cardiothoracic_area_ratio).toFixed(1)}% · unverified</p>}
    {result && <details className="mt-2"><summary>Save to fetus history</summary>
      <label className="field-label">Review credential<input className="field-control" type="password" autoComplete="off" value={token} onChange={(event) => setToken(event.target.value)} /></label>
      <button type="button" className="secondary-button" disabled={!token || busy} onClick={() => calculate(true)}>Save measurement</button>
    </details>}
    {saved && <p role="status">Measurement saved with reviewer and source contours.</p>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </Section>
}
