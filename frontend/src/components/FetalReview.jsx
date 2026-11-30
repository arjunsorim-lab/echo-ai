import { useState } from 'react'
import { Section } from './WorkspaceUI'
import { workspaceService } from '../api/workspaceService'

export default function FetalReview({ imageId, imageUrl, metadata, onMeasurementHistory }) {
  const [token, setToken] = useState('')
  const [scanId, setScanId] = useState('')
  const [fetus, setFetus] = useState('1')
  const [findings, setFindings] = useState('')
  const [history, setHistory] = useState([])
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const [identity, setIdentity] = useState({ pregnancy: '', fetus: '', reason: '' })
  const [longitudinal, setLongitudinal] = useState(null)
  const [measurementHistory, setMeasurementHistory] = useState(null)
  const [measurementReason, setMeasurementReason] = useState('')

  const [correction, setCorrection] = useState(null)

  async function downloadLandmarkLabels() {
    setBusy(true)
    setMessage('')
    try {
      const data = await workspaceService.exportLandmarkArchive(imageId, token)
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = `landmark-labels-${imageId}.zip`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Could not export landmark labels.')
    } finally {
      setBusy(false)
    }
  }

  async function saveCorrection(entry) {
    setBusy(true)
    setMessage('')
    try {
      const points = JSON.parse(correction.points)
      const result = entry.result
      if (result.method === 'paired-contour-area') {
        if (!Array.isArray(points?.heart) || !Array.isArray(points?.thorax)) throw new Error('Enter both heart and thoracic contour point lists.')
        const replaced = new Set((measurementHistory?.measurements || []).map((row) => row.supersedes).filter(Boolean))
        const related = (measurementHistory?.measurements || []).filter((row) => row.measurement_id && !replaced.has(row.measurement_id) && row.result.method === 'paired-contour-area' && row.result.anatomical_view === result.anatomical_view && row.result.region_id === result.region_id)
        if (related.length !== 3) throw new Error('Reload all three current paired contour measurements before correcting them.')
        await workspaceService.measureFetalContours(imageId, {
          heart: points.heart, thorax: points.thorax, region_id: result.region_id,
          anatomical_view: result.anatomical_view, supersedes: related.map((row) => row.measurement_id), reason: measurementReason,
        }, token)
        setCorrection(null)
        const { data } = await workspaceService.fetalMeasurementHistory(imageId, token)
        setMeasurementHistory(data)
        onMeasurementHistory?.(imageId, data)
        setMessage('Corrected contours saved for review. Review the replacement measurements.')
        return
      }
      if (!Array.isArray(points) || (entry.result.method?.includes('landmark') || entry.result.method === 'calibrated-distance') && points.length !== entry.result.points.length) {
        throw new Error('Enter the original number of landmark points.')
      }
      const revision = { supersedes: entry.measurement_id, reason: measurementReason }
      if (result.method === 'calibrated-distance' || result.method === 'unsigned-landmark-angle') {
        await workspaceService.measureFetalLandmarks(imageId, points, result.name, result.region_id, result.anatomical_view, token, revision)
      } else {
        await workspaceService.measureFetalChamber(imageId, { ...revision, points, chamber: result.name.replace(/ area$/, ''), region_id: result.region_id, anatomical_view: result.anatomical_view, cardiac_phase: result.cardiac_phase || null }, token)
      }
      setCorrection(null)
      const { data } = await workspaceService.fetalMeasurementHistory(imageId, token)
      setMeasurementHistory(data)
      onMeasurementHistory?.(imageId, data)
      setMessage('Corrected measurement saved for review.')
    } catch (error) {
      const detail = error.response?.data?.detail
      setMessage(typeof detail === 'string' ? detail : 'Could not save correction. Enter valid original-image coordinates.')
    } finally { setBusy(false) }
  }

  async function reviewMeasurement(id, state) {
    setBusy(true); setMessage('')
    try {
      if (id && state) await workspaceService.reviewFetalMeasurement(imageId, id, token, { state, reason: measurementReason })
      const { data } = await workspaceService.fetalMeasurementHistory(imageId, token)
      setMeasurementHistory(data)
      onMeasurementHistory?.(imageId, data)
      if (state) setMessage('Measurement review saved.')
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Could not load or save measurement review.')
    } finally { setBusy(false) }
  }

  async function loadIdentity(save) {
    setBusy(true)
    setMessage('')
    try {
      if (save) {
        await workspaceService.assignFetalIdentity(imageId, identity, token)
        setMeasurementHistory(null)
        onMeasurementHistory?.(imageId, null)
      }
      setLongitudinal((await workspaceService.fetalIdentityHistory(imageId, token)).data)
    } catch (error) {
      const detail = error.response?.data?.detail
      setMessage(typeof detail === 'string' ? detail : 'Enter valid identifiers and an assignment reason.')
    } finally { setBusy(false) }
  }

  async function review(state) {
    setBusy(true)
    setMessage('')
    try {
      if (state) {
        await workspaceService.saveFetalReview(imageId, token, {
          scan_id: Number(scanId), fetus_number: Number(fetus), findings, state,
        })
      }
      const response = await workspaceService.fetalReviewHistory(imageId, token)
      setHistory(response.data)
      if (state) setMessage(state === 'approved' ? 'Approved findings are available in the linked report.' : 'Draft saved.')
    } catch (error) {
      const detail = error.response?.data?.detail
      setMessage(typeof detail === 'string' ? detail : 'Enter a report ID, fetus number, and reviewed findings.')
    } finally {
      setBusy(false)
    }
  }

  return <Section title="Cardiologist review">
    <form className="space-y-3" onSubmit={(event) => event.preventDefault()}>
      <label className="field-label">Review credential<input className="field-control" type="password" autoComplete="off" disabled={busy} value={token} onChange={(event) => { setToken(event.target.value); setHistory([]); setMeasurementHistory(null); onMeasurementHistory?.(imageId, null) }} /></label>
      <div className="space-y-2 rounded-lg border border-slate-200 p-3"><h4 className="font-semibold">Individual measurements</h4>
        <p className="text-sm">Enter your review credential above, then load saved landmark or chamber measurements for the assigned fetus.</p>
        <button type="button" className="secondary-button" disabled={busy || !token} onClick={() => reviewMeasurement()}>Load measurements</button>
        <button type="button" className="secondary-button" disabled={busy || !token} onClick={downloadLandmarkLabels}>Export approved landmark labels</button>
        {measurementHistory && !measurementHistory.measurements.some((entry) => entry.measurement_id) && <p role="status" className="text-sm">No saved individual measurements for this image and fetus.</p>}
        {measurementHistory?.measurements.some((entry) => entry.measurement_id) && <label className="field-label">Review reason<input className="field-control" value={measurementReason} onChange={(event) => setMeasurementReason(event.target.value)} /></label>}
        {measurementHistory?.measurements?.filter((entry) => entry.measurement_id).map((entry) => {
          const superseded = measurementHistory.measurements.some((row) => row.supersedes === entry.measurement_id)
          const review = measurementHistory.reviews.filter((event) => event.measurement_id === entry.measurement_id).at(-1)
          return <article key={entry.measurement_id} className="my-2 rounded border p-3 text-sm"><p>{entry.result.name}: {entry.result.value.toFixed(2)} {entry.result.unit} · {entry.result.anatomical_view} · {superseded ? 'Superseded' : review?.state || 'unreviewed'}</p><p>{entry.result.source} · saved by {entry.reviewer} · {entry.timestamp}</p>{imageUrl && metadata?.width && metadata?.height && <div className="relative my-2 inline-block max-w-full"><img src={imageUrl} alt={`Source image for ${entry.result.name}`} className="block max-h-64 max-w-full"/><svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${metadata.width} ${metadata.height}`} preserveAspectRatio="none">{entry.result.contours ? Object.entries(entry.result.contours).map(([name, points]) => <polygon key={name} points={points.map((point) => point.join(',')).join(' ')} fill="none" stroke={name === 'heart' ? '#2dd4bf' : '#fbbf24'} strokeWidth="2" vectorEffect="non-scaling-stroke"/>) : entry.result.points?.length > 1 ? <polyline points={[...entry.result.points, ...(entry.result.method === 'polygon-area' || !entry.result.method ? entry.result.points.slice(0, 1) : [])].map((point) => point.join(',')).join(' ')} fill="none" stroke="#2dd4bf" strokeWidth="2" vectorEffect="non-scaling-stroke"/> : null}</svg></div>}<p>{entry.result.points?.length ? `Original image points: ${entry.result.points.map((point) => point.join(', ')).join(' · ')}` : entry.result.contours ? 'Paired heart and thoracic contours are shown above.' : ''}</p>{review && <p>Last review: {review.reviewer} · {review.timestamp} · {review.reason}</p>}<div className="flex gap-2"><button type="button" className="secondary-button" disabled={busy || superseded || !measurementReason.trim()} onClick={() => reviewMeasurement(entry.measurement_id, 'rejected')}>Reject</button><button type="button" className="primary-button" disabled={busy || superseded || !measurementReason.trim() || !entry.result.calibration || entry.result.method === 'unsigned-landmark-angle'} onClick={() => reviewMeasurement(entry.measurement_id, 'approved')}>Approve measurement</button><button type="button" className="secondary-button" disabled={busy || superseded} onClick={() => setCorrection({ id: entry.measurement_id, points: JSON.stringify(entry.result.method === 'paired-contour-area' ? entry.result.contours : entry.result.points) })}>Correct {entry.result.method === 'paired-contour-area' ? 'contours' : 'coordinates'}</button></div>
          {correction?.id === entry.measurement_id && <div><label className="field-label">{entry.result.method === 'paired-contour-area' ? 'Heart and thoracic contour points' : 'Original-image coordinates'}<textarea className="field-control" value={correction.points} onChange={(event) => setCorrection({ ...correction, points: event.target.value })} /></label><button type="button" className="secondary-button" disabled={busy || !measurementReason.trim()} onClick={() => saveCorrection(entry)}>Save correction</button></div>}</article>
        })}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="field-label">Saved fetal echo report ID<input className="field-control" type="number" min="1" value={scanId} onChange={(event) => setScanId(event.target.value)} /></label>
        <label className="field-label">Fetus number in report<input className="field-control" type="number" min="1" max="20" value={fetus} onChange={(event) => setFetus(event.target.value)} /></label>
      </div>
      <label className="field-label">Clinician findings<textarea className="field-control" rows="4" maxLength={8000} value={findings} onChange={(event) => setFindings(event.target.value)} /></label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="secondary-button" disabled={busy || !token} onClick={() => review()}>Load audit history</button>
        <button type="button" className="secondary-button" disabled={busy || !token || !scanId || !findings.trim()} onClick={() => review('draft')}>Save draft</button>
        <button type="button" className="primary-button" disabled={busy || !token || !scanId || !findings.trim()} onClick={() => review('approved')}>Approve for report</button>
      </div>
      <details>
        <summary>Longitudinal fetus record</summary>
        <p className="text-sm">Use the same pregnancy and fetus identifiers across visits for this patient.</p>
        <div className="grid gap-2 sm:grid-cols-3">
          {Object.entries({ pregnancy: 'Pregnancy identifier', fetus: 'Fetus identifier', reason: 'Assignment or correction reason' }).map(([key, label]) =>
            <label className="field-label" key={key}>{label}<input className="field-control" value={identity[key]} onChange={(event) => setIdentity({ ...identity, [key]: event.target.value })} /></label>)}
        </div>
        <div className="my-2 flex flex-wrap gap-2">
          <button type="button" className="secondary-button" disabled={!token || busy} onClick={() => loadIdentity(false)}>Load fetus history</button>
          <button type="button" className="secondary-button" disabled={!token || busy || Object.values(identity).some((value) => !value.trim())} onClick={() => loadIdentity(true)}>Assign fetus</button>
        </div>
        {longitudinal?.identity && <p className="text-sm">Pregnancy {longitudinal.identity.pregnancy} · Fetus {longitudinal.identity.fetus}</p>}
        {longitudinal?.measurements.map((row) => <div className="grid grid-cols-[1fr_3fr_auto] items-center gap-2 text-sm" key={row._id}>
          <span>Visit {row.visit_id}</span>
          <meter className="w-full" min="0" max="1" value={row.contours.result.cardiothoracic_area_ratio} aria-label={`Area ratio at visit ${row.visit_id}`} />
          <span>{(row.contours.result.cardiothoracic_area_ratio * 100).toFixed(1)}% · unverified</span>
        </div>)}
        {longitudinal?.assignments.map((event, index) => <p key={index} className="text-xs">{event.timestamp} · {event.reviewer} · {event.pregnancy} / {event.fetus} · {event.reason}</p>)}
      </details>
      <p role="status">{message}</p>
      {history.map((entry) => <article key={entry.id} className="rounded border p-2 text-sm">
        <p>{entry.state} · {entry.reviewer} · {entry.created_at} UTC · Fetus {entry.fetus_number} · Report #{entry.scan_id}</p>
        <p className="whitespace-pre-wrap">{entry.findings}</p>
      </article>)}
    </form>
  </Section>
}
