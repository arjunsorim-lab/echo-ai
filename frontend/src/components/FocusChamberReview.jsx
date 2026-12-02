import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import FetalContours from './FetalContours'

export default function FocusChamberReview() {
  const [credential, setCredential] = useState('')
  const [token, setToken] = useState('')
  const [split, setSplit] = useState('training')
  const [batch, setBatch] = useState(null)
  const [source, setSource] = useState(null)
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState('')
  const index = batch?.images.findIndex((row) => row.source_image_id === source?.source_image_id) ?? -1

  async function openSource(id, reviewToken = token) {
    setBusy(true)
    setSource(null)
    setError('')
    try {
      setSource(await workspaceService.focusReviewSource(reviewToken, id))
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not load the FOCUS image.')
    } finally {
      setBusy(false)
    }
  }

  async function openBatch(offset) {
    setBusy(true)
    setError('')
    setBatch(null)
    setSource(null)
    const reviewToken = credential.trim()
    try {
      const page = await workspaceService.focusReviewBatch(reviewToken, split, offset)
      setToken(reviewToken)
      setBatch(page)
      const first = page.images.find((row) => ['pending', 'unreviewed'].includes(row.status)) || page.images[0]
      if (first) await openSource(first.source_image_id, reviewToken)
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not load the FOCUS batch.')
    } finally {
      setBusy(false)
    }
  }

  function updateStatus(status, reload) {
    const id = source.source_image_id
    setBatch((page) => ({ ...page, images: page.images.map((row) => row.source_image_id === id ? { ...row, status } : row) }))
    if (reload) openSource(id)
  }

  return <details id="focus-chamber-review" className="rounded-lg border border-slate-200 bg-white p-4">
    <summary className="cursor-pointer font-semibold">FOCUS chamber annotation batch</summary>
    <p className="my-2 text-sm text-slate-600">Open ten public research images at a time. Any review here stays separate from patient records.</p>
    <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); openBatch(0) }}>
      <label className="field-label">FOCUS reviewer credential<input className="field-control" type="password" autoComplete="off" value={credential} disabled={busy || editing} onChange={(event) => setCredential(event.target.value)} /></label>
      <label className="field-label">Source partition<select className="field-control" value={split} disabled={busy || editing} onChange={(event) => { setSplit(event.target.value); setBatch(null); setSource(null) }}><option value="training">Training</option><option value="validation">Validation</option><option value="testing">Testing</option></select></label>
      <button type="submit" className="primary-button" disabled={busy || editing || !credential.trim()}>Open batch</button>
    </form>
    {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
    {busy && <p role="status">Loading FOCUS images…</p>}
    {batch && <div className="my-3 flex flex-wrap items-end gap-2">
      <label className="field-label">FOCUS source image<select className="field-control" value={source?.source_image_id || ''} disabled={busy || editing} onChange={(event) => { if (event.target.value) openSource(event.target.value) }}><option value="">Choose an image</option>{batch.images.map((row) => <option key={row.source_image_id} value={row.source_image_id}>{row.source_image_id} · {row.status}</option>)}</select></label>
      <button type="button" className="secondary-button" disabled={busy || editing || index < 1} onClick={() => openSource(batch.images[index - 1].source_image_id)}>Previous image</button>
      <button type="button" className="secondary-button" disabled={busy || editing || index < 0 || index >= batch.images.length - 1} onClick={() => openSource(batch.images[index + 1].source_image_id)}>Next image</button>
      <button type="button" className="secondary-button" disabled={busy || editing || batch.offset === 0} onClick={() => openBatch(batch.offset - 10)}>Previous batch</button>
      <button type="button" className="secondary-button" disabled={busy || editing || batch.offset + 10 >= batch.total} onClick={() => openBatch(batch.offset + 10)}>Next batch</button>
    </div>}
    {source && <>
      <p className="mb-2 text-sm">{source.patient_group_verified ? 'Patient grouping verified.' : 'Patient grouping pending. You can review this image now. Export requires verified grouping.'} <a className="text-teal-700 underline" href={source.dataset_url}>FOCUS source and licence</a></p>
      <FetalContours key={source.source_image_id} researchSource={source} reviewToken={token} onSaved={updateStatus} onResearchBusy={setEditing}
        image={{ url: source.image_url }} metadata={{ width: source.width, height: source.height, format: 'PNG' }}
        panel={{ id: 1, bounds: [0, 0, source.width, source.height], preview: source.image_url }} />
    </>}
  </details>
}
