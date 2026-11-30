import { useEffect, useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

export default function FetalDicomCine({ imageId, onAnalysis }) {
  const [metadata, setMetadata] = useState(null)
  const [frame, setFrame] = useState(0)
  const [marks, setMarks] = useState({})
  const [phaseSizes, setPhaseSizes] = useState({ edArea: '', esArea: '', edWidth: '', esWidth: '' })
  const [region, setRegion] = useState([])
  const [track, setTrack] = useState(null)
  const [tracking, setTracking] = useState(false)
  const [message, setMessage] = useState('')
  const [marking, setMarking] = useState(false)
  const [beats, setBeats] = useState([])
  const [functionResult, setFunctionResult] = useState(null)

  async function selectRegion(event) {
    if (!marking || tracking) return
    const element = event.currentTarget
    const bounds = element.getBoundingClientRect()
    const width = element.naturalWidth
    const height = element.naturalHeight
    if (!width || !height) return
    const point = [
      Math.floor((event.clientX - bounds.left) * width / bounds.width),
      Math.floor((event.clientY - bounds.top) * height / bounds.height),
    ]
    if (region.length === 0) {
      setRegion([point])
      return
    }
    setTracking(true)
    setMarking(false)
    setRegion([])
    const [firstX, firstY] = region[0]
    const [x, y] = point
    try {
      const response = await workspaceService.trackFetalCine(imageId, frame, [
        Math.min(firstX, x), Math.min(firstY, y), Math.abs(firstX - x), Math.abs(firstY - y),
      ])
      setTrack({ ...response.data, width, height })
      setMessage(response.data.complete ? 'Tracking complete.' : 'The tracker stopped when the template match weakened.')
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Region tracking failed.')
    } finally {
      setTracking(false)
    }
  }
  useEffect(() => {
    let active = true
    workspaceService.dicomCine(imageId).then((response) => {
      if (active) setMetadata(response.data)
    }).catch(() => {})
    return () => { active = false }
  }, [imageId])
  async function updateFunctionAnalysis() {
    setMessage('')
    try {
      const numberOrNull = (value) => value === '' ? null : Number(value)
      const result = (await workspaceService.analyseFetalCine(imageId, {
        beats,
        end_diastolic_frame: marks['End diastole'] ?? null,
        end_systolic_frame: marks['End systole'] ?? null,
        ed_area: numberOrNull(phaseSizes.edArea), es_area: numberOrNull(phaseSizes.esArea),
        ed_dimension: numberOrNull(phaseSizes.edWidth), es_dimension: numberOrNull(phaseSizes.esWidth),
      })).data
      setFunctionResult(result)
      onAnalysis?.(result)
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Could not calculate cardiac cine measurements.')
    }
  }
  if (!metadata) return null
  const timing = metadata.timestamps_seconds
  const tracked = track?.track.find((item) => item.frame === frame)
  const canMeasurePhases = marks['End diastole'] != null && marks['End systole'] != null && marks['End diastole'] < marks['End systole']
    && ((phaseSizes.edArea !== '' && phaseSizes.esArea !== '') || (phaseSizes.edWidth !== '' && phaseSizes.esWidth !== ''))
  return <Section title="DICOM cine frames" description={metadata.timing_source || 'This recording has no usable acquisition timestamps.'}>
    <div className="relative inline-block max-w-full">
      <img className={`block max-h-96 max-w-full ${marking ? 'cursor-crosshair' : ''}`} src={workspaceService.dicomCineFrame(imageId, frame)} alt={`Cine frame ${frame + 1}`} onClick={selectRegion} />
      {tracked && <span className="pointer-events-none absolute border-2 border-teal-400" style={{
        left: `${100 * tracked.x / track.width}%`, top: `${100 * tracked.y / track.height}%`,
        width: `${100 * tracked.width / track.width}%`, height: `${100 * tracked.height / track.height}%`,
      }} />}
    </div>
    <label className="field-label">Frame {frame + 1} of {metadata.frame_count}
      <input type="range" disabled={marking || tracking} min="0" max={metadata.frame_count - 1} value={frame} onChange={(event) => setFrame(Number(event.target.value))} />
    </label>
    {timing && <p className="text-sm">{timing[frame].toFixed(3)} s</p>}
    <div className="flex flex-wrap gap-2">
      {['End diastole', 'End systole'].map((phase) => <button key={phase} type="button" className="secondary-button" onClick={() => { setMarks({ ...marks, [phase]: frame }); setPhaseSizes({ edArea: '', esArea: '', edWidth: '', esWidth: '' }) }}>
        Mark {phase.toLowerCase()}
      </button>)}
    </div>
    <div className="my-2 flex flex-wrap gap-2">
      <button type="button" className="secondary-button" disabled={tracking} onClick={() => {
        setRegion([]); setTrack(null); setMarking(!marking); setMessage(marking ? '' : 'Click two opposite corners around the cardiac region.')
      }}>{marking ? 'Cancel region selection' : 'Track cardiac region'}</button>
      {timing && <button type="button" className="secondary-button" disabled={beats.length > 0 && frame <= beats.at(-1)} onClick={() => setBeats([...beats, frame])}>Mark next beat</button>}
      {beats.length > 0 && <button type="button" className="secondary-button" onClick={() => setBeats([])}>Clear beats</button>}
      {timing && <button type="button" className="secondary-button" disabled={beats.length < 2 && !canMeasurePhases} onClick={updateFunctionAnalysis}>Update cardiac function analysis</button>}
    </div>
    <p role="status" className="text-sm">{tracking ? 'Tracking region…' : message}</p>
    {timing && beats.length > 0 && <p className="text-sm">Marked beat frames {beats.map((index) => index+1).join(', ')} · values are calculated after you update the scientific analysis.</p>}
    <div className="mt-2 flex gap-2">{Object.entries(marks).map(([phase, index]) => <button key={phase} type="button" className="secondary-button" onClick={() => setFrame(index)}>{phase} · frame {index + 1}</button>)}</div>
    {marks['End diastole'] != null && marks['End systole'] != null && marks['End diastole'] !== marks['End systole'] && <details className="mt-2">
      <summary>Manual systolic function calculations</summary>
      <p className="text-sm">Use corresponding measurements for the same chamber at the two marked frames.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {Object.entries({ edArea: 'End-diastolic area (mm²)', esArea: 'End-systolic area (mm²)', edWidth: 'End-diastolic dimension (mm)', esWidth: 'End-systolic dimension (mm)' }).map(([key, label]) =>
          <label className="field-label" key={key}>{label}<input className="field-control" type="number" step="any" min="0" value={phaseSizes[key]} onChange={(event) => setPhaseSizes({ ...phaseSizes, [key]: event.target.value })} /></label>)}
      </div>
      {functionResult?.measurements?.filter((item) => item.unit === '%').map((item) => <p key={item.name}>{item.name} {item.value.toFixed(1)}% · unverified</p>)}
    </details>}
    {functionResult && !functionResult.measurements.length && <p className="text-sm">No supported temporal measurement is available yet.</p>}
  </Section>
}
