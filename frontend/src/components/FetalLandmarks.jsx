import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

const labels = ['Landmark distance', 'Cardiac axis angle', 'Left ventricular dimension', 'Right ventricular dimension', 'Left ventricular length', 'Right ventricular length', 'Left atrial dimension', 'Right atrial dimension', 'Interventricular septal thickness', 'Ventricular free-wall thickness', 'Mitral annulus', 'Tricuspid annulus', 'Aortic valve diameter', 'Pulmonary valve diameter', 'Aortic diameter', 'Pulmonary artery diameter', 'Superior vena cava diameter', 'Aortic isthmus diameter', 'Ductal arch diameter', 'Other major vessel diameter']

export default function FetalLandmarks({ image, metadata, panel, anatomicalView, landmarkViews, landmarkModelConfigured, onMeasurement, onInvalidate, onSaved, allowedLabels = labels, initialLabel }) {
  const options = labels.filter((option) => allowedLabels.includes(option)
    && (!landmarkViews || landmarkViews[option]?.includes(anatomicalView)))
  const [selectedLabel, setLabel] = useState(initialLabel || options[0])
  const label = options.includes(selectedLabel) ? selectedLabel : options[0]
  const [cardiacPhase, setCardiacPhase] = useState('unknown')
  const axis = label === 'Cardiac axis angle'
  const required = axis ? 3 : 2
  const [points, setPoints] = useState([])
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const calibrated = metadata?.spatial_regions?.length > 0
  const canUsePixelCoordinates = ['JPEG', 'PNG', 'DICOM', 'DICOM cine'].includes(metadata?.format)
  const canMeasure = Boolean(anatomicalView && (!axis || calibrated))

  async function selectPoint(event) {
    if (busy || !canMeasure) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const point = [
      Math.min(metadata.width - 1, Math.floor((event.clientX - bounds.left) / bounds.width * metadata.width)),
      Math.min(metadata.height - 1, Math.floor((event.clientY - bounds.top) / bounds.height * metadata.height)),
    ]
    if (panel && (point[0] < panel.bounds[0] || point[1] < panel.bounds[1] || point[0] >= panel.bounds[0] + panel.bounds[2] || point[1] >= panel.bounds[1] + panel.bounds[3])) {
      setError('Place landmarks inside the selected panel.')
      return
    }
    onInvalidate?.(label)
    const next = points.length < required ? [...points, point] : [point]
    setPoints(next)
    setResult(null)
    setError('')
    if (next.length !== required) return
    setBusy(true)
    try {
      const response = await workspaceService.measureFetalLandmarks(image.id, next, label, panel?.id, anatomicalView, undefined, { cardiac_phase: cardiacPhase })
      setResult(response.data)
      onMeasurement({ ...response.data, name: response.data.label, image_id: image.id, verified: false })
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not calculate the measurement.')
    } finally {
      setBusy(false)
    }
  }

  async function predict(save = false) {
    setBusy(true)
    setError('')
    try {
      const { data } = await workspaceService.predictFetalLandmarks(image.id, {
        label, anatomical_view: anatomicalView, region_id: panel?.id,
        cardiac_phase: cardiacPhase, save,
      }, token)
      setPoints(data.points)
      setResult(data)
      onMeasurement({ ...data, name: data.label, image_id: image.id })
      if (save) onSaved?.()
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Landmark inference failed.')
    } finally {
      setBusy(false)
    }
  }

  async function saveEvidence() {
    setBusy(true)
    setError('')
    try {
      const options = { cardiac_phase: cardiacPhase }
      if (result?.model_version) {
        options.model_version = result.model_version
        if (result.checkpoint_sha256) options.checkpoint_sha256 = result.checkpoint_sha256
      }
      const { data } = await workspaceService.measureFetalLandmarks(image.id, points, label, panel?.id, anatomicalView, token, options)
      setResult(data)
      onSaved?.()
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not save measurement evidence.')
    } finally {
      setBusy(false)
    }
  }

  if (!metadata?.width || !metadata?.height || (!calibrated && !canUsePixelCoordinates)) return null
  if (!options.length) return <p className="mt-2 text-sm text-slate-600">
    <a href="#measure-panel" className="text-teal-700 underline">Select a compatible anatomical view</a> to place landmarks for this measurement.
  </p>
  const lines = points.length >= 2 ? [points.slice(0, 2), ...(axis && points.length === 3 ? [[points[0], points[2]]] : [])] : []
  const imagePanel = <div className="relative inline-block max-w-full">
    <img src={image.url} alt={`Source ultrasound panel for ${label}`} onClick={canMeasure ? selectPoint : undefined} className={`block max-h-96 max-w-full${canMeasure ? ' cursor-crosshair' : ''}`} />
    <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${metadata.width} ${metadata.height}`} preserveAspectRatio="none">
      {panel && <rect x={panel.bounds[0]} y={panel.bounds[1]} width={panel.bounds[2]} height={panel.bounds[3]} fill="none" stroke="white" strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />}
      {lines.map((line, index) => <polyline key={index} points={line.map(([x, y]) => `${x},${y}`).join(' ')} fill="none" stroke="#fbbf24" strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
    </svg>
    {points.map(([x, y], index) => <span key={index} className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-teal-600" style={{left: `${100 * (x + 0.5) / metadata.width}%`, top: `${100 * (y + 0.5) / metadata.height}%`}} />)}
  </div>
  return <Section title="Landmark measurement" description={anatomicalView || 'Confirm the anatomical view before interpreting the measurement.'}>
    {options.length > 1 && <label className="field-label">Measurement<select className="field-control" value={label} disabled={busy} onChange={(event) => {
        setLabel(event.target.value); setPoints([]); setResult(null); setError('')
      }}>{options.map((option) => <option key={option}>{option}</option>)}</select></label>}
    {!axis && <label className="field-label">Cardiac phase<select className="field-control" value={cardiacPhase} disabled={busy} onChange={(event) => { setCardiacPhase(event.target.value); setPoints([]); setResult(null); setError('') }}><option value="unknown">Not specified</option><option value="systole">Systole</option><option value="diastole">Diastole</option></select></label>}
      <p className="mb-2 text-sm">{axis ? (calibrated ? 'Click the vertex, a point on the cardiac axis, and a point on the reference axis.' : 'A calibrated ultrasound region is required to calculate a geometric cardiac axis.') : calibrated ? 'Click the two anatomical endpoints inside the selected calibrated region.' : 'Click the two anatomical endpoints. This uncalibrated result is in pixels and is for research comparison only.'}</p>
      {landmarkModelConfigured !== false && <button type="button" className="secondary-button" disabled={busy || !canMeasure} onClick={() => predict()}>Run configured landmark model</button>}
      {imagePanel}
      <p role="status" className="text-sm">{busy ? 'Calculating…' : result ? `${result.label} ${result.value.toFixed(2)} ${result.unit} · ${result.model_version ? 'model candidate' : 'manual landmarks'} · requires clinician verification` : ''}</p>
      {result && <details><summary>Save landmark evidence</summary>
        <label className="field-label">Review credential<input type="password" className="field-control" value={token} onChange={(event) => setToken(event.target.value)} /></label>
        <button type="button" className="secondary-button" disabled={!token || busy || Boolean(result.measurement_id)} onClick={saveEvidence}>Save measurement</button>
        {result.measurement_id && <p role="status">Saved for measurement review.</p>}
      </details>}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {!calibrated && !axis && <p className="mt-2 text-xs text-amber-800">No spatial calibration is present. Distances are pixels, not millimetres, and cannot be clinically approved.</p>}
  </Section>
}
