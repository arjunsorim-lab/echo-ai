import { useState } from 'react'
import { Section } from './WorkspaceUI'
import { workspaceService } from '../api/workspaceService'

export default function FetalReview({ imageId }) {
  const [token, setToken] = useState('')
  const [scanId, setScanId] = useState('')
  const [fetus, setFetus] = useState('1')
  const [findings, setFindings] = useState('')
  const [history, setHistory] = useState([])
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  const [identity, setIdentity] = useState({ pregnancy: '', fetus: '', reason: '' })
  const [longitudinal, setLongitudinal] = useState(null)

  async function loadIdentity(save) {
    setBusy(true)
    setMessage('')
    try {
      if (save) await workspaceService.assignFetalIdentity(imageId, identity, token)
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
      <label className="field-label">Review credential<input className="field-control" type="password" autoComplete="off" value={token} onChange={(event) => { setToken(event.target.value); setHistory([]) }} /></label>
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
