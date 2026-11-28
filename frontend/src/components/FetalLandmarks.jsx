import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

const labels = ['Landmark distance', 'Cardiac axis angle', 'Left ventricular dimension', 'Right ventricular dimension', 'Left atrial dimension', 'Right atrial dimension', 'Mitral annulus', 'Tricuspid annulus', 'Aortic valve diameter', 'Pulmonary valve diameter', 'Aortic diameter', 'Pulmonary artery diameter', 'Other major vessel diameter']

export default function FetalLandmarks({ image, metadata }) {
  const [label, setLabel] = useState(labels[0])
  const axis = label === 'Cardiac axis angle'
  const required = axis ? 3 : 2
  const [points, setPoints] = useState([])
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const calibrated = metadata?.spatial_regions?.length > 0

  async function selectPoint(event) {
    if (busy) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const point = [
      Math.min(metadata.width - 1, Math.floor((event.clientX - bounds.left) / bounds.width * metadata.width)),
      Math.min(metadata.height - 1, Math.floor((event.clientY - bounds.top) / bounds.height * metadata.height)),
    ]
    const next = points.length < required ? [...points, point] : [point]
    setPoints(next)
    setResult(null)
    setError('')
    if (next.length !== required) return
    setBusy(true)
    try {
      const response = await workspaceService.measureFetalLandmarks(image.id, next, label)
      setResult(response.data)
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not calculate the distance.')
    } finally {
      setBusy(false)
    }
  }

  return <Section title="Cardiac landmarks">
    {calibrated ? <>
      <label className="field-label">Measurement<select className="field-control" value={label} disabled={busy} onChange={(event) => {
        setLabel(event.target.value); setPoints([]); setResult(null); setError('')
      }}>{labels.map((option) => <option key={option}>{option}</option>)}</select></label>
      <p className="mb-2 text-sm">{axis ? 'Click the vertex, a point on the cardiac axis, and a point on the reference axis. The result is the unsigned angle.' : 'Click the two ends of the structure within the same calibrated region.'}</p>
      <div className="relative inline-block max-w-full">
        <img src={image.url} alt="DICOM reference for landmark placement" onClick={selectPoint} className="block max-h-96 max-w-full cursor-crosshair" />
        {points.map(([x, y], index) => <span key={index} className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-teal-600" style={{left: `${100 * (x + 0.5) / metadata.width}%`, top: `${100 * (y + 0.5) / metadata.height}%`}} />)}
      </div>
      <p role="status" className="text-sm">{busy ? 'Calculating…' : result ? `${result.label} ${result.value.toFixed(2)} ${result.unit} · manual landmarks · requires clinician verification` : ''}</p>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    </> : <p className="text-sm">A DICOM image with spatial calibration is required for distances in millimetres.</p>}
  </Section>
}
