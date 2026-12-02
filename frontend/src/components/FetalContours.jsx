import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

export default function FetalContours({ image, metadata, panel, anatomicalView, onMeasurement, onInvalidate, onResult, onSaved, chamberPair, pairTitle, researchSource, reviewToken, onResearchBusy }) {
  const initial = researchSource?.history?.at(-1)
  const [target, setTarget] = useState(researchSource ? 'Left ventricle' : chamberPair?.[0] || 'heart')
  const [cardiacPhase, setCardiacPhase] = useState(initial?.cardiac_phase === 'unknown' ? '' : initial?.cardiac_phase || '')
  const [contours, setContours] = useState({ heart: [], thorax: [], 'Left ventricle': [], 'Right ventricle': [], 'Left atrium': [], 'Right atrium': [], ...initial?.contours })
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [localToken, setToken] = useState('')
  const token = researchSource ? reviewToken : localToken
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [editingPoint, setEditingPoint] = useState(null)
  const [sourceImageId, setSourceImageId] = useState('')
  const [focusSourceConfirmed, setFocusSourceConfirmed] = useState(Boolean(initial?.mask_preview))
  const [annotationReason, setAnnotationReason] = useState('')
  const [annotationHistory, setAnnotationHistory] = useState(researchSource?.history || [])
  const [trainingAnnotation, setTrainingAnnotation] = useState(initial ? { ...initial, review: initial.decisions.at(-1), current: true } : null)
  const [annotationMessage, setAnnotationMessage] = useState('')
  const chamberNames = ['Left ventricle', 'Right ventricle', 'Left atrium', 'Right atrium']
  const researchDirty = researchSource && trainingAnnotation?.mask_preview && (
    chamberNames.some((name) => JSON.stringify(contours[name]) !== JSON.stringify(trainingAnnotation.contours[name]))
    || (cardiacPhase || 'unknown') !== trainingAnnotation.cardiac_phase
  )
  const pairRatioName = chamberPair?.[0] === 'Left ventricle' ? 'LV/RV area ratio' : 'LA/RA area ratio'
  if (!metadata?.width || !metadata?.height || (!metadata?.spatial_regions?.length && !['JPEG', 'PNG'].includes(metadata?.format))) return null

  function invalidateComparison() {
    if (chamberPair) {
      chamberPair.forEach((name) => onInvalidate?.(`${name} area`))
      onInvalidate?.(pairRatioName)
    } else if (!['heart', 'thorax'].includes(target)) onInvalidate?.(`${target} area`)
    else onInvalidate?.()
  }

  function addPoint(event) {
    if (busy) return
    const bounds = event.currentTarget.getBoundingClientRect()
    const point = [
      Math.min(metadata.width - 1, Math.floor((event.clientX - bounds.left) * metadata.width / bounds.width)),
      Math.min(metadata.height - 1, Math.floor((event.clientY - bounds.top) * metadata.height / bounds.height)),
    ]
    if (panel && (point[0] < panel.bounds[0] || point[1] < panel.bounds[1] || point[0] >= panel.bounds[0] + panel.bounds[2] || point[1] >= panel.bounds[1] + panel.bounds[3])) {
      setError('Place contour points inside the selected panel.')
      return
    }
    setError('')
    setContours((current) => ({ ...current, [target]: editingPoint === null ? [...current[target], point] : current[target].map((old, index) => index === editingPoint ? point : old) }))
    setEditingPoint(null)
    setResult(null)
    setSaved(false)
    invalidateComparison()
  }

  async function calculate(persist = false) {
    setBusy(true)
    setSaved(false)
    setError('')
    setResult(null)
    try {
      if (!['heart', 'thorax'].includes(target)) {
        const data = (await workspaceService.measureFetalChamber(image.id, { chamber: target, points: contours[target], region_id: panel?.id ?? null, anatomical_view: anatomicalView || '', cardiac_phase: cardiacPhase || null }, persist ? token : undefined)).data
        onMeasurement(data)
        setResult({ chamber: data })
        setSaved(persist)
        if (persist) onSaved?.()
        return
      }
      const data = (await workspaceService.measureFetalContours(image.id, { heart: contours.heart, thorax: contours.thorax, region_id: panel?.id ?? null, anatomical_view: anatomicalView || '' }, persist ? token : undefined)).data
      setResult(data)
      onResult?.(data)
      const review = { verified: false, reviewer: data.reviewer, source: data.source || 'Manual contours in calibrated DICOM', image_id: image.id, region_id: data.region_id, anatomical_view: data.anatomical_view, contours: data.contours, calibration: data.calibration }
      onMeasurement({ name: 'Cardiac area', value: data.heart_mm2 ?? data.heart_pixels2, unit: data.calibration ? 'mm²' : 'pixels²', ...review })
      onMeasurement({ name: 'Thoracic area', value: data.thorax_mm2 ?? data.thorax_pixels2, unit: data.calibration ? 'mm²' : 'pixels²', ...review })
      onMeasurement({ name: 'Cardiothoracic area ratio', value: data.cardiothoracic_area_ratio * 100, unit: '%', ...review })
      setSaved(persist)
      if (persist) onSaved?.()
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not measure these contours.')
    } finally {
      setBusy(false)
    }
  }

  async function calculatePair(persist = false) {
    setBusy(true)
    setSaved(false)
    setError('')
    setResult(null)
    try {
      const data = (await workspaceService.measureFetalChamberPair(image.id, {
        pair: chamberPair[0] === 'Left ventricle' ? 'ventricles' : 'atria',
        first: contours[chamberPair[0]], second: contours[chamberPair[1]],
        region_id: panel?.id ?? null, anatomical_view: 'Four-chamber view',
        cardiac_phase: cardiacPhase || 'unknown',
      }, persist ? token : undefined)).data
      data.measurements.forEach((measurement) => onMeasurement?.(measurement))
      setResult({ comparison: data })
      setSaved(persist)
      if (persist) onSaved?.()
    } catch (failure) {
      setError(failure.response?.data?.detail || 'Could not calculate the paired chamber areas.')
    } finally {
      setBusy(false)
    }
  }

  const chamberColours = {
    'Left ventricle': '#ef5959', 'Right ventricle': '#5091f5',
    'Left atrium': '#f2be42', 'Right atrium': '#43af7e',
  }

  async function loadAnnotations() {
    setBusy(true)
    setAnnotationMessage('')
    try {
      const result = await workspaceService.getChamberAnnotations(image.id, token)
      const saved = result.data.annotations || []
      setAnnotationHistory(saved)
      const current = saved.filter((entry) => entry.current && entry.region_id === (panel?.id ?? null)).at(-1)
      if (current) {
        setTrainingAnnotation(current)
        setContours((previous) => ({ ...previous, ...current.contours }))
        setAnnotationMessage(`Loaded saved ${current.review?.state || 'pending'} annotation from ${current.reviewer}.`)
      } else {
        setTrainingAnnotation(null)
        setAnnotationMessage('No saved annotation exists for this panel yet.')
      }
    } catch (failure) {
      setAnnotationMessage(failure.response?.data?.detail || 'Could not load saved chamber annotations.')
    } finally {
      setBusy(false)
    }
  }

  async function saveTrainingAnnotation() {
    setBusy(true)
    onResearchBusy?.(true)
    setAnnotationMessage('')
    try {
      const body = {
        region_id: panel?.id,
        anatomical_view: 'Four-chamber view',
        cardiac_phase: cardiacPhase || 'unknown',
        contours: Object.fromEntries(chamberNames.map((name) => [name, contours[name]])),
        source_dataset: 'FOCUS',
        source_license: 'CC-BY-4.0',
        source_image_id: sourceImageId.trim(),
        reason: annotationReason.trim(),
        supersedes: trainingAnnotation?.annotation_id || null,
      }
      const data = researchSource
        ? await workspaceService.saveFocusReviewSource(token, researchSource.source_image_id, {
          contours: body.contours, anatomical_view: body.anatomical_view, cardiac_phase: body.cardiac_phase,
          reason: body.reason, supersedes: body.supersedes,
        })
        : (await workspaceService.saveChamberAnnotation(image.id, body, token)).data
      const saved = { ...data, current: true }
      setTrainingAnnotation(saved)
      setAnnotationHistory((previous) => [...previous.map((entry) => ({ ...entry, current: false })), saved])
      setAnnotationMessage('Five-class mask saved as pending review. It is not included in training export yet.')
      onSaved?.('pending')
    } catch (failure) {
      setAnnotationMessage(failure.response?.data?.detail || 'Could not save this chamber annotation.')
    } finally {
      setBusy(false)
      onResearchBusy?.(false)
    }
  }

  async function reviewTrainingAnnotation(state) {
    if (!trainingAnnotation?.annotation_id && (!researchSource || state !== 'rejected')) return
    setBusy(true)
    onResearchBusy?.(true)
    setAnnotationMessage('')
    try {
      const decision = { state, reason: annotationReason.trim() }
      const annotationId = trainingAnnotation?.annotation_id
      const review = researchSource
        ? await workspaceService.decideFocusReviewSource(token, researchSource.source_image_id, annotationId, decision)
        : (await workspaceService.reviewChamberAnnotation(image.id, annotationId, token, decision)).data
      const reviewed = { ...trainingAnnotation, review }
      if (researchSource) reviewed.decisions = [...(trainingAnnotation?.decisions || []), review]
      setTrainingAnnotation(reviewed)
      setAnnotationHistory((previous) => previous.map((entry) => entry.annotation_id === reviewed.annotation_id ? reviewed : entry))
      setAnnotationMessage(state === 'approved'
        ? 'Annotation approved. Training export requires verified patient grouping.'
        : 'Annotation rejected. It will be excluded from training export.')
      onSaved?.(state, !annotationId)
    } catch (failure) {
      setAnnotationMessage(failure.response?.data?.detail || 'Could not save the annotation review.')
    } finally {
      setBusy(false)
      onResearchBusy?.(false)
    }
  }

  async function exportReviewedAnnotations() {
    setBusy(true)
    setAnnotationMessage('')
    try {
      const blob = await workspaceService.exportChamberTrainingDataset(token)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'focus-chamber-annotations.zip'
      link.click()
      URL.revokeObjectURL(url)
      setAnnotationMessage('Downloaded current approved FOCUS image and mask pairs.')
    } catch (failure) {
      const response = failure.response?.data
      const data = response instanceof Blob
        ? await response.text().then(JSON.parse).catch(() => ({}))
        : response
      const detail = data?.detail
      setAnnotationMessage(detail || 'No approved FOCUS annotations are available to export.')
    } finally {
      setBusy(false)
    }
  }

  return <Section title={researchSource ? 'Trace the four chambers' : pairTitle || 'Cardiac and thoracic contours'}>
    <p className="mb-2 text-sm">{researchSource ? 'Confirm this is a usable four-chamber view. Trace the LV, RV, LA and RA as four separate contours.' : `Trace each boundary on the same confirmed four-chamber panel and cardiac phase. ${metadata.spatial_regions?.length ? 'Calibrated DICOM regions are used when available.' : 'Uncalibrated areas are research pixel² values; the same-frame area ratio remains dimensionless.'}`}</p>
    <label className="field-label">Anatomical structure<select className="field-control" value={target} onChange={(event) => { setTarget(event.target.value); setEditingPoint(null) }}>
      {!chamberPair && !researchSource && <><option value="heart">Heart</option><option value="thorax">Thorax</option></>}{(chamberPair || chamberNames).map((name) => <option key={name} value={name}>{name}{researchSource ? ` (${contours[name].length} points)` : ''}</option>)}
    </select></label>
    {(!chamberPair || chamberPair.length > 0) && <label className="field-label">Cardiac phase (if known)<select className="field-control" value={cardiacPhase} onChange={(event) => { setCardiacPhase(event.target.value); setResult(null); setSaved(false); invalidateComparison() }}><option value="">Not known</option><option value="systole">Systole</option><option value="diastole">Diastole</option></select></label>}
    <div className="relative inline-block max-w-full">
      <img src={image.url} alt="Ultrasound for manual contour tracing" onClick={addPoint} className="block max-h-96 max-w-full cursor-crosshair" />
      <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${metadata.width} ${metadata.height}`} preserveAspectRatio="none">
        {Object.entries(contours).map(([key, points]) => <polygon key={key} points={points.map((point) => point.join(',')).join(' ')} fill={chamberColours[key] || 'none'} fillOpacity={chamberColours[key] ? 0.13 : 0} stroke={chamberColours[key] || (key === 'heart' ? '#2dd4bf' : '#fbbf24')} strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
        {panel && <rect x={panel.bounds[0]} y={panel.bounds[1]} width={panel.bounds[2]} height={panel.bounds[3]} fill="none" stroke="#fff" strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
    {contours[target].length > 0 && <div className="mt-2 flex flex-wrap gap-2" aria-label="Edit contour points">{contours[target].map((point, index) => <button type="button" key={index} className="secondary-button" disabled={busy} aria-pressed={editingPoint === index} onClick={() => setEditingPoint(index)}>Point {index + 1}: {point[0]}, {point[1]}</button>)}</div>}
    {editingPoint !== null && <p className="text-sm">Click the image to move point {editingPoint + 1}.</p>}
    <div className="flex gap-2">
      <button type="button" className="secondary-button" disabled={busy} onClick={() => { setContours({ ...contours, [target]: [] }); setResult(null); setSaved(false); invalidateComparison() }}>Clear boundary</button>
      <button type="button" className="secondary-button" disabled={busy || !contours[target].length} onClick={() => { setContours({ ...contours, [target]: contours[target].slice(0, -1) }); setResult(null); setSaved(false); invalidateComparison() }}>Undo last point</button>
      {!chamberPair && !researchSource && <button type="button" className="primary-button" disabled={busy || (['heart', 'thorax'].includes(target) ? contours.heart.length < 3 || contours.thorax.length < 3 : contours[target].length < 3)} onClick={() => calculate()}>Calculate area</button>}
      {chamberPair && <button type="button" className="primary-button" disabled={busy || chamberPair.some((name) => contours[name].length < 3)} onClick={() => calculatePair()}>Calculate comparison</button>}
    </div>
    {result?.comparison && <div role="status" className="mt-2 space-y-1 text-sm"><p>{result.comparison.measurements.slice(0, 2).map((row) => `${row.name}: ${row.value.toFixed(2)} ${row.unit}`).join(' · ')}</p><p>{result.comparison.ratio_name}: {result.comparison.ratio.toFixed(3)} · {result.comparison.unit} area inputs · same panel and phase · unverified candidate</p><p className="text-xs text-slate-600">The ratio is dimensionless. Pixel² inputs are not physical areas.</p></div>}
    {result?.chamber ? <p role="status" className="text-sm">{result.chamber.name}: {result.chamber.value.toFixed(2)} {result.chamber.unit} · unverified</p> : result && !result.comparison && <p role="status" className="text-sm">Cardiac area {(result.heart_mm2 ?? result.heart_pixels2).toFixed(2)} {result.calibration ? 'mm²' : 'pixels²'} · Thoracic area {(result.thorax_mm2 ?? result.thorax_pixels2).toFixed(2)} {result.calibration ? 'mm²' : 'pixels²'} · Area ratio {(100 * result.cardiothoracic_area_ratio).toFixed(1)}% · unverified; clinician verification required</p>}
    {(result?.calibration || result?.chamber || result?.comparison) && <details className="mt-2"><summary>Save to fetus history</summary>
      <label className="field-label">Review credential<input className="field-control" type="password" autoComplete="off" value={token} onChange={(event) => setToken(event.target.value)} /></label>
      <button type="button" className="secondary-button" disabled={!token || busy} onClick={() => result?.comparison ? calculatePair(true) : calculate(true)}>Save measurement</button>
    </details>}
    {saved && <p role="status">Measurement saved with reviewer and source contours.</p>}
    {!chamberPair && <details open={researchSource ? true : undefined} className="mt-4 rounded-lg border border-slate-200 p-3">
      <summary className="cursor-pointer font-semibold">Create or review a five-class training mask</summary>
      <p className="mt-2 text-sm text-slate-600">{researchSource ? 'Unpainted pixels become background. Review the generated mask before approving. Save before opening the next image.' : 'Draw separate LV, RV, LA and RA boundaries on a FOCUS four-chamber source image. The backend verifies the uploaded pixels against the archive. Only approved masks with verified patient grouping enter training export.'}</p>
      <div className="my-2 flex flex-wrap gap-3 text-xs">
        {chamberNames.map((name) => <span key={name} className="inline-flex items-center gap-1"><i className="h-3 w-3 rounded-full" style={{ backgroundColor: chamberColours[name] }} />{name}</span>)}
        <span className="inline-flex items-center gap-1"><i className="h-3 w-3 rounded-full bg-slate-900" />Background (automatic)</span>
      </div>
      {!researchSource && <><label className="field-label">Cardiologist review credential<input className="field-control" type="password" autoComplete="off" value={token} onChange={(event) => setToken(event.target.value)} /></label>
      <label className="field-label">FOCUS source image path<input className="field-control" value={sourceImageId} onChange={(event) => setSourceImageId(event.target.value)} placeholder="training/images/001.png" /></label>
      <label className="flex items-start gap-2 py-2 text-sm"><input type="checkbox" checked={focusSourceConfirmed} onChange={(event) => setFocusSourceConfirmed(event.target.checked)} /><span>I verified this image comes from the FOCUS CC BY 4.0 release.</span></label></>}
      {researchSource && <label className="flex items-start gap-2 py-2 text-sm"><input type="checkbox" checked={focusSourceConfirmed} onChange={(event) => setFocusSourceConfirmed(event.target.checked)} /><span>I confirmed a usable four-chamber view.</span></label>}
      <label className="field-label">Annotation or review reason<input className="field-control" value={annotationReason} onChange={(event) => setAnnotationReason(event.target.value)} placeholder="Required for audit history" /></label>
      <div className="flex flex-wrap gap-2">
        {!researchSource && <button type="button" className="secondary-button" disabled={busy || !token} onClick={loadAnnotations}>Load saved annotations</button>}
        <button type="button" className="primary-button" disabled={busy || !token || !focusSourceConfirmed || (!researchSource && !sourceImageId.trim()) || !annotationReason.trim() || !panel?.id || chamberNames.some((name) => contours[name].length < 3)} onClick={saveTrainingAnnotation}>Save chamber mask for review</button>
        {(trainingAnnotation?.annotation_id || researchSource) && <>
          <button type="button" className="secondary-button" disabled={busy || !token || !annotationReason.trim()} onClick={() => reviewTrainingAnnotation('rejected')}>{researchSource && !trainingAnnotation?.mask_preview ? 'Reject source image' : 'Reject mask'}</button>
          <button type="button" className="secondary-button" disabled={busy || !token || !annotationReason.trim() || (researchSource && (!trainingAnnotation?.mask_preview || researchDirty))} onClick={() => reviewTrainingAnnotation('approved')}>Approve for research training</button>
        </>}
        <button type="button" className="secondary-button" disabled={busy || !token} onClick={exportReviewedAnnotations}>Export approved image/mask pairs</button>
      </div>
      {trainingAnnotation?.mask_preview && <div className="mt-3 flex flex-wrap items-start gap-4"><figure><figcaption className="mb-1 text-xs text-slate-600">Source panel</figcaption><img src={panel?.preview || image.url} alt="Source panel for chamber labels" className="max-h-52 bg-black" /></figure><figure><figcaption className="mb-1 text-xs text-slate-600">Generated categorical mask</figcaption><img src={trainingAnnotation.mask_preview} alt="Generated five-class mask; black is background" className="max-h-52 bg-black" /></figure></div>}
      {trainingAnnotation && <p className="mt-2 text-sm">Status: {trainingAnnotation.review?.state || trainingAnnotation.review_status || 'pending review'}{trainingAnnotation.review && ` · ${trainingAnnotation.review.reviewer} · ${trainingAnnotation.review.reason}`}</p>}
      {researchSource && annotationHistory.length > 0 && <details className="mt-2 text-sm">
        <summary>Annotation and review history</summary>
        <ol className="mt-2 space-y-2">
          {annotationHistory.map((entry) => <li key={entry.annotation_id}>
            {entry.timestamp} · {entry.reviewer} · {entry.reason}
            {entry.decisions?.map((decision, index) => <p key={index} className="ml-4">{decision.timestamp} · {decision.reviewer} · {decision.state} · {decision.reason}</p>)}
          </li>)}
        </ol>
      </details>}
      {!researchSource && annotationHistory.filter((entry) => !entry.current).map((entry) => <p className="text-xs text-slate-500" key={entry.annotation_id}>Superseded annotation {entry.annotation_id.slice(0, 8)} · {entry.reviewer} · {entry.reason}</p>)}
      {annotationMessage && <p role="status" className="mt-2 text-sm">{annotationMessage}</p>}
    </details>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </Section>
}
