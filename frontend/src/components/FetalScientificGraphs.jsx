import ScientificBarChart, { SourceReportedAxisChart } from './ScientificBarChart'
import { useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import FetalContours from './FetalContours'
import FetalLandmarks from './FetalLandmarks'

function SegmentationDiagnostics({ diagnostics, overlay, originalFallback, title }) {
  const figures = [
    { src: diagnostics?.original_panel || originalFallback, label: 'Original panel', alt: 'Original selected ultrasound panel' },
    { src: diagnostics?.preprocessed_panel, label: 'Preprocessed model input', alt: 'Preprocessed model input' },
    { src: diagnostics?.predicted_mask, label: 'Predicted mask', alt: 'Predicted segmentation mask' },
    { src: diagnostics?.overlay || overlay, label: 'Segmentation overlay', alt: title || 'Segmentation overlay on ultrasound' },
  ].filter((figure) => figure.src)
  return <>
    <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
      {figures.map((figure) => <figure key={figure.label}>
        <img src={figure.src} alt={figure.alt} className="h-40 w-full bg-black object-contain" />
        <figcaption>{figure.label}</figcaption>
      </figure>)}
    </div>
    {diagnostics && <p className="mt-2 text-xs text-slate-600">
      Model input: {diagnostics.preprocessing || 'model-specific preprocessing'}.
      {diagnostics.text_cleanup && <> {diagnostics.text_cleanup.method}; {diagnostics.text_cleanup.regions.length} printed-label region(s) detected; {diagnostics.text_cleanup.removed_pixels} text pixels suppressed.</>}
      {' '}Source coordinates are preserved.
    </p>}
  </>
}

function ChamberClassReview({ image, segmentation, onReviewed }) {
  const [classes, setClasses] = useState(() => Object.fromEntries(
    Object.entries(segmentation.anatomical_channels || {}).map(([index, name]) => [name, Number(index)]),
  ))
  const [token, setToken] = useState('')
  const [reason, setReason] = useState('')
  const [message, setMessage] = useState('')
  const [saving, setSaving] = useState(false)
  const names = ['Left ventricle', 'Right ventricle', 'Left atrium', 'Right atrium', 'Background']
  const mappingLocked = segmentation.mapping_locked === true
  async function save(action) {
    setSaving(true); setMessage('')
    try {
      const result = await workspaceService.reviewChamberClasses(image.id, token, { action, mask_id: segmentation.mask_id, classes: action === 'identify' ? Object.fromEntries(names.map((name) => [name, Number(classes[name])])) : {}, reason })
      setMessage(action === 'reject' ? 'Mask rejected.' : 'Class identification saved. Areas are research candidates.')
      onReviewed?.(result?.data || { action })
    } catch (failure) { setMessage(failure.response?.data?.detail || 'Could not save class review.') }
    finally { setSaving(false) }
  }
  const chosen = names.map((name) => classes[name])
  const valid = chosen.every((value) => value !== undefined && value !== '') && new Set(chosen.map(Number)).size === 5
  const maskEligible = segmentation.quality_control?.measurements_eligible !== false
  const initialBackground = segmentation.background_channel
    ?? Object.entries(segmentation.anatomical_channels || {}).find(([, name]) => name === 'Background')?.[0]
    ?? 4
  const changedBackground = !mappingLocked && Number(classes.Background) !== Number(initialBackground)
  return <details className="mt-3"><summary className="cursor-pointer font-medium">Clinician: review chamber masks for this image</summary>
    <p className="mt-2 text-xs text-amber-800">{mappingLocked
      ? `The evaluated model uses the verified mapping: ${segmentation.mapping_source}. Confirm that these masks fit this image, or reject them. This does not approve clinical measurements.`
      : 'The model class order is a research proposal. Verify or correct every class for this image. This does not approve the masks or measurements.'}</p>
    {names.map((name) => <label className="field-label" key={name}>{name}<select className="field-control" disabled={mappingLocked} value={classes[name] ?? ''} onChange={(event) => setClasses({ ...classes, [name]: event.target.value })}><option value="">Select class</option>{Object.keys(segmentation.channel_pixel_counts || {}).map((index) => <option key={index} value={index}>Class {index}</option>)}</select></label>)}
    <label className="field-label">Review credential<input className="field-control" type="password" autoComplete="off" value={token} onChange={(event) => setToken(event.target.value)} /></label>
    <label className="field-label">Review reason<input className="field-control" value={reason} onChange={(event) => setReason(event.target.value)} /></label>
    <button type="button" className="secondary-button" disabled={(!maskEligible && !changedBackground) || !valid || !token || !reason.trim() || saving} onClick={() => save('identify')}>Save class identification</button>
    {!maskEligible && <p role="status" className="text-amber-800">{mappingLocked
      ? 'This model mask failed technical checks. Reviewers can reject it.'
      : 'The mask failed checks with the proposed background class. If you confirm a different background class, the app will check the mask again before saving.'}</p>}
    <button type="button" className="secondary-button" disabled={!token || !reason.trim() || saving} onClick={() => save('reject')}>Reject mask</button>
    <p role="status" className="text-sm">{message}</p>
  </details>
}

function FocusDatasetComparison({ focus, panel, image }) {
  const { counts, edges, n, mean, sample_sd: sd, box } = focus.reference
  const candidate = Number.isFinite(focus.cardiothoracic_area_ratio) ? 100 * focus.cardiothoracic_area_ratio : null
  const low = Math.min(edges[0], candidate ?? mean)
  const high = Math.max(edges.at(-1), candidate ?? mean)
  const x = (value) => 48 + 500 * (value - low) / (high - low)
  const maxCount = Math.max(...counts, 1)
  const metrics = focus.metrics || {}
  return <div className="space-y-3">
    <p>Panel {focus.region_id ?? '• single frame'} · FOCUS research prediction · unverified</p>
    {focus.calibrated_areas && <p>Predicted areas: cardiac {focus.calibrated_areas.cardiac_area_mm2.toFixed(2)} mm² · thoracic {focus.calibrated_areas.thoracic_area_mm2.toFixed(2)} mm² · calibrated research masks, unverified.</p>}
    <p>{candidate === null ? 'Image ratio withheld because the predicted masks failed quality checks.' : `Unverified cardiothoracic area ratio ${candidate.toFixed(2)}%`} · FOCUS mean {mean.toFixed(2)}% · sample SD {sd.toFixed(2)} percentage points · n = {n}</p>
    {focus.flags?.map((flag) => <p key={flag} role="status" className="text-amber-800">{flag}</p>)}
    <svg viewBox="0 0 580 220" role="img" aria-label="FOCUS held-out cardiothoracic area ratio distribution" className="w-full max-w-2xl">
      {counts.map((count, index) => <rect key={index} x={x(edges[index])} y={166 - 142 * count / maxCount}
        width={Math.max(0, x(edges[index + 1]) - x(edges[index]) - 1)} height={142 * count / maxCount} fill="#4686ad">
        <title>{`${edges[index].toFixed(2)}–${edges[index + 1].toFixed(2)}% · ${count} images`}</title>
      </rect>)}
      <line x1={48} x2={548} y1={166} y2={166} stroke="currentColor" />
      <text x={45} y={28} textAnchor="end" fontSize={12}>{maxCount}</text>
      <text x={45} y={166} textAnchor="end" fontSize={12}>0</text>
      {[0, 1, 2, 3, 4].map((i) => {
        const value = low + (high - low) * i / 4
        return <text key={i} x={x(value)} y={184} textAnchor="middle" fontSize={12}>{value.toFixed(1)}%</text>
      })}
      <line x1={x(mean)} x2={x(mean)} y1={18} y2={166} stroke="#23475c" strokeWidth={2} strokeDasharray="5 4"><title>Dataset mean</title></line>
      {candidate !== null && <line x1={x(candidate)} x2={x(candidate)} y1={18} y2={166} stroke="#cb6d25" strokeWidth={3}><title>Uploaded image candidate</title></line>}
      <text x={298} y={208} textAnchor="middle" fontSize={13}>Research ratio distribution · dashed mean · orange unverified mask ratio</text>
    </svg>
    {box?.length === 5 && <figure>
      <figcaption>FOCUS box plot · median {box[2].toFixed(2)}% · whiskers show observed minimum and maximum</figcaption>
      <svg viewBox="0 0 580 48" role="img" aria-label="FOCUS box plot on the histogram scale" className="w-full max-w-2xl">
        <line x1={x(box[0])} x2={x(box[4])} y1={24} y2={24} stroke="currentColor" />
        <rect x={x(box[1])} width={x(box[3]) - x(box[1])} y={14} height={20} fill="#cbd5e1" stroke="currentColor" />
        {[box[0], box[2], box[4]].map((value, index) => <line key={index} x1={x(value)} x2={x(value)} y1={14} y2={34} stroke="currentColor" />)}
        {candidate !== null && <line x1={x(candidate)} x2={x(candidate)} y1={5} y2={43} stroke="#cb6d25" strokeWidth={3} />}
      </svg>
    </figure>}
    <p className="text-xs text-slate-600">FOCUS v1.0 held-out annotated images. Research comparison only. Gestational age and acquisition phase may differ.</p>
    {Number.isFinite(metrics.heart_dice) && Number.isFinite(metrics.thorax_dice) && <p>Supplied model evaluation · heart Dice {metrics.heart_dice.toFixed(3)} · thorax Dice {metrics.thorax_dice.toFixed(3)} · {metrics.test_images} images
      {Number.isFinite(metrics.ratio_mae_percentage_points) && ` · ratio MAE ${metrics.ratio_mae_percentage_points.toFixed(2)} percentage points`}
    </p>}
  </div>
}

// Names match the existing landmark and contour endpoints.
export const graphDefinitions = [
  { id: 'ratio', title: 'Cardiothoracic area ratio', names: ['Cardiothoracic area ratio'], unit: '%', needs: 'Save cardiac and thoracic contours from the same calibrated four-chamber image.' },
  { id: 'ventricular-area', title: 'LV and RV area comparison', names: ['Left ventricle area', 'Right ventricle area', 'LV/RV area ratio'], unit: 'mm²', units: ['mm²', 'pixels²', 'ratio'], needs: 'Trace the LV and RV boundaries in the same four-chamber view and cardiac phase.' },
  { id: 'atrial-area', title: 'LA and RA area comparison', names: ['Left atrium area', 'Right atrium area', 'LA/RA area ratio'], unit: 'mm²', units: ['mm²', 'pixels²', 'ratio'], needs: 'Trace the LA and RA boundaries in the same four-chamber view and cardiac phase.' },
  { id: 'ventricular-dimension', title: 'Ventricular dimension comparison', names: ['Left ventricular dimension', 'Right ventricular dimension'], unit: 'mm', units: ['mm', 'pixels'], needs: 'Place LV and RV calipers in the same view and cardiac phase. Calibration is needed for millimetres.' },
  { id: 'valve', title: 'Valve diameter comparison', names: ['Mitral annulus', 'Tricuspid annulus', 'Aortic valve diameter', 'Pulmonary valve diameter'], unit: 'mm', units: ['mm', 'pixels'], needs: 'Place two annulus endpoints in a suitable valve view. Calibration is needed for millimetres.' },
  { id: 'vessel', title: 'Great vessel diameter comparison', names: ['Aortic diameter', 'Pulmonary artery diameter', 'Superior vena cava diameter', 'Aortic isthmus diameter', 'Ductal arch diameter', 'Other major vessel diameter'], unit: 'mm', units: ['mm', 'pixels'], needs: 'Place two vessel-wall endpoints in a suitable view. Calibration is needed for millimetres.' },
]

const landmarkOptions = {
  'ventricular-dimension': ['Left ventricular dimension', 'Right ventricular dimension'],
  valve: ['Mitral annulus', 'Tricuspid annulus', 'Aortic valve diameter', 'Pulmonary valve diameter'],
  vessel: ['Aortic diameter', 'Pulmonary artery diameter', 'Superior vena cava diameter', 'Aortic isthmus diameter', 'Ductal arch diameter', 'Other major vessel diameter'],
}

export default function FetalScientificGraphs({ image, axis, records, regions = [], contourReady, focus, chamberSegmentation, busy, onSegment, onChamberReviewed, metadata, panel, anatomicalView, landmarkViews, landmarkModelConfigured, onMeasurement, onSaved, onInvalidate }) {
  const validAxis = Number.isFinite(axis?.value) && axis.value >= 0 && axis.value <= 180
  const savedAxis = records.filter((row) => row.name === 'Cardiac axis angle' && row.unit === 'degrees'
    && row.calibration && row.decision?.state !== 'rejected' && !row.quality_flags?.length
    && Number.isFinite(row.value) && row.value >= 0 && row.value <= 180)
  const focusHasRatio = Number.isFinite(focus?.cardiothoracic_area_ratio)
  const landmarkTool = (id, allowedLabels) => image && metadata && <FetalLandmarks
    key={`landmarks-${image.id}-${id}-${panel?.id || 'single'}-${anatomicalView}`} image={image} metadata={metadata}
    panel={panel} anatomicalView={anatomicalView} allowedLabels={allowedLabels} landmarkViews={landmarkViews}
    landmarkModelConfigured={landmarkModelConfigured} onMeasurement={onMeasurement} onSaved={onSaved} onInvalidate={onInvalidate} />
  return <div className="space-y-4">
    {(chamberSegmentation || focus?.diagnostics || (image && regions.length > 1)) && <div id="chamber-model-output" className="rounded-lg border border-slate-200 p-4">
      <h4 className="font-semibold">{chamberSegmentation?.overlay ? `${chamberSegmentation.model_name || 'DPC-MSGATNet'} chamber candidates` : 'Model diagnostics'}</h4>
      {chamberSegmentation?.overlay ? <>
        <p className="mt-2 text-sm text-amber-800">Research output · unverified per-image masks. Image-specific review is enabled only when technical mask checks pass.</p>
        {chamberSegmentation.review_action && <p role="status">{chamberSegmentation.review_action === 'reject' ? 'Mask rejected' : 'Chamber identities recorded by reviewer'}{chamberSegmentation.review_details?.reviewer ? ` · ${chamberSegmentation.review_details.reviewer}` : ''}{chamberSegmentation.review_details?.reason ? ` · ${chamberSegmentation.review_details.reason}` : ''}</p>}
        <p className="mt-2 text-xs text-slate-600">Mapping source: {chamberSegmentation.mapping_source || 'unconfirmed'}. Status: {chamberSegmentation.measurement_status || 'unverified research mask'}.</p>
        {chamberSegmentation.quality_control?.flags?.map((flag) => <p key={flag} role="status" className="mt-2 text-sm text-amber-800">{flag}</p>)}
        {image && <ChamberClassReview key={`${image.id}-${chamberSegmentation.region_id}-${chamberSegmentation.mask_id}`} image={image} segmentation={chamberSegmentation} onReviewed={onChamberReviewed} />}
      </> : !focus?.diagnostics && <p className="mt-2 text-sm">{chamberSegmentation?.reason || (busy ? 'Running analysis…' : 'Choose the four-chamber panel to run the model.')}</p>}
      {(focus?.diagnostics || chamberSegmentation?.diagnostics || chamberSegmentation?.channel_pixel_counts) && <details className="mt-3 text-sm">
        <summary className="cursor-pointer font-medium">Model diagnostics</summary>
        {focus?.diagnostics && <section className="mt-3 space-y-2"><h5 className="font-medium">FOCUS U-Net</h5>
          <SegmentationDiagnostics diagnostics={focus.diagnostics} overlay={focus.overlay}
            originalFallback={regions.find(({ id }) => id === focus.region_id)?.preview || image?.url}
            title="FOCUS heart and thorax overlay" />
          {focus.developer_diagnostics && <p className="text-xs text-slate-600">Diagnostic mask pixels: heart {Number(focus.developer_diagnostics.cardiac_area_pixels).toLocaleString()} · thorax {Number(focus.developer_diagnostics.thoracic_area_pixels).toLocaleString()} · dimensions {focus.developer_diagnostics.mask_shape.join(' × ')}.</p>}
        </section>}
        {chamberSegmentation?.diagnostics && <section className="mt-4 space-y-2"><h5 className="font-medium">{chamberSegmentation.model_name || 'DPC-MSGATNet'}</h5>
          <SegmentationDiagnostics diagnostics={chamberSegmentation.diagnostics} overlay={chamberSegmentation.overlay}
            originalFallback={regions.find(({ id }) => id === chamberSegmentation.region_id)?.preview || image?.url}
            title="DPC segmentation overlay on the original panel" />
          {chamberSegmentation.label_map && <figure><img src={`data:image/png;base64,${chamberSegmentation.label_map}`} alt="Raw numbered segmentation mask" className="max-h-56 bg-black object-contain" /><figcaption>Numbered output mask</figcaption></figure>}
        </section>}
        {chamberSegmentation?.channel_pixel_counts && <div className="mt-3 space-y-1 text-xs" aria-label="Diagnostic numbered segmentation class pixel counts">
          {Object.entries(chamberSegmentation.channel_pixel_counts).map(([index, count]) => <p key={index}>{chamberSegmentation.anatomical_channels?.[index] || `Class ${index}`} · {index}: {Number(count).toLocaleString()} pixels</p>)}
        </div>}
      </details>}
      {regions.length > 1 && <label className="field-label mt-3">Select panel for automatic FOCUS and chamber analysis
        <select className="field-control" value="" disabled={busy} onChange={(event) => {
          if (event.target.value) onSegment?.(Number(event.target.value))
        }}>
          <option value="">Select four-chamber panel</option>
          {regions.map((region) => <option key={region.id} value={region.id}>Panel {region.id}{region.view ? ` · ${region.view}` : ''}</option>)}
        </select>
      </label>}
    </div>}
    <div className="rounded-lg border border-slate-200 p-4">
      <h4 className="font-semibold">Cardiac axis</h4>
      {validAxis && <>{image && <img src={image.url} alt="Source ultrasound for cardiac axis" className="mt-2 max-h-56 max-w-full bg-slate-950 object-contain" />}<SourceReportedAxisChart measurement={axis} /></>}
      {savedAxis.length > 0 && <>{savedAxis.map((row, index) => <div key={row.measurement_id || index}>
        <ScientificBarChart title="Landmark angle candidate" records={[row]} unit="degrees" sourceImage={image}
          sourcePanel={regions.find(({ id }) => id === row.region_id)?.preview ? { url: regions.find(({ id }) => id === row.region_id).preview } : null} />
        {row.overlay && <img src={row.overlay} alt="Predicted cardiac axis and reference lines" className="max-h-56"/>}
      </div>)}<p className="text-xs text-amber-800">Unsigned geometric angle; a clinical cardiac-axis convention has not been established.</p></>}
      {!validAxis && !savedAxis.length && <p className="mt-2 text-sm text-slate-600">A readable source-reported cardiac axis or saved calibrated landmark angle is required for this graph.</p>}
      {landmarkTool('axis', ['Cardiac axis angle'])}
    </div>
    {graphDefinitions.map((definition) => {
      const units = definition.units || [definition.unit]
      const eligible = records.filter((row) => {
        const dimensionlessCandidate = row.unit === 'ratio' && (row.model_candidate || row.contours || row.annotation_coordinates)
        const researchPixels = ['pixels', 'pixels²'].includes(row.unit) && row.research_candidate === true
          && Boolean(row.points || row.contours || row.annotation_coordinates)
        return definition.names.includes(row.name) && units.includes(row.unit)
          && (row.calibration || dimensionlessCandidate || researchPixels
            || (definition.id === 'ratio' && (row.contours || row.model_candidate || row.annotation_coordinates)))
          && !row.quality_flags?.length && row.decision?.state !== 'rejected'
          && Number.isFinite(row.value) && row.value > 0
      })
      // Separate differing view, method, phase and protocol; these are not interchangeable.
      const groups = new Map()
      eligible.forEach((row) => {
        const sharedMask = Boolean(row.annotation_coordinates?.label_map && row.model_candidate)
        const missingContext = !row.anatomical_view || (!row.cardiac_phase && !sharedMask) || !row.method
        const key = JSON.stringify([row.unit, row.image_id, row.region_id ?? row.panel_id ?? null, row.frame_id ?? null, row.anatomical_view || '', row.cardiac_phase || '', row.method || '', row.reference_protocol || '', row.verified ? 'approved' : 'unverified', sharedMask || '', missingContext ? (row.measurement_id || row.name) : ''])
        if (!groups.has(key)) groups.set(key, [])
        groups.get(key).push(row)
      })
      const segmentationMatchesImage = Boolean(image && chamberSegmentation && String(chamberSegmentation.image_id) === String(image.id))
      const segmentationMatchesPanel = segmentationMatchesImage && (panel
        ? String(panel.id) === String(chamberSegmentation.region_id)
        : regions.length <= 1 && chamberSegmentation.region_id == null)
      const comparisonPanel = (segmentationMatchesPanel ? regions.find(({ id }) => String(id) === String(chamberSegmentation?.region_id)) : null) || panel
      const chamberPair = definition.id === 'ventricular-area'
        ? ['Left ventricle', 'Right ventricle']
        : definition.id === 'atrial-area' ? ['Left atrium', 'Right atrium'] : null
      const chamberMappingConfirmed = chamberSegmentation?.review_action === 'identify'
        || (chamberSegmentation?.mapping_locked === true && chamberSegmentation?.mapping_verified === true)
      return <div key={definition.id} className="rounded-lg border border-slate-200 p-4">
        <h4 className="font-semibold">{definition.title}</h4>
        {['ventricular-area', 'atrial-area'].includes(definition.id) && image && <div className="mt-2 text-sm">
          <div className="grid gap-3 sm:grid-cols-2">
            <figure><img src={segmentationMatchesPanel && chamberSegmentation?.diagnostics?.original_panel || comparisonPanel?.preview || image.url} alt={`Original ${comparisonPanel?.id ? `panel ${comparisonPanel.id}` : anatomicalView || 'four-chamber'} ultrasound`} className="max-h-56 w-full bg-black object-contain"/><figcaption className="mt-1 text-xs text-slate-600">Original source panel · {comparisonPanel?.id ? `Panel ${comparisonPanel.id}` : anatomicalView || 'view not confirmed'}</figcaption></figure>
            <figure>{segmentationMatchesPanel && chamberMappingConfirmed && chamberSegmentation?.pair_overlays?.[definition.id] && chamberSegmentation?.quality_control?.measurements_eligible && chamberSegmentation?.review_action !== 'reject' ? <img src={chamberSegmentation.pair_overlays[definition.id]} alt={`${chamberPair[0]} and ${chamberPair[1]} segmentation overlay`} className="max-h-56 w-full bg-black object-contain"/> : <div className="flex min-h-32 items-center justify-center bg-slate-100 p-3 text-xs text-slate-600">No valid pair-specific overlay is available for this panel.</div>}<figcaption className="mt-1 text-xs text-slate-600">{chamberPair.join(' / ')} · {segmentationMatchesPanel ? chamberSegmentation?.model_name || 'Automatic mask' : 'No current panel result'} · {segmentationMatchesPanel ? chamberSegmentation?.measurement_status || 'not run' : 'not run'}</figcaption></figure>
          </div>
          {segmentationMatchesPanel && chamberSegmentation?.quality_control?.flags?.map((flag) => <p role="status" key={flag} className="mt-2 text-sm text-amber-800">Automatic mask withheld: {flag}</p>)}
          {segmentationMatchesPanel && chamberSegmentation?.quality_control?.measurements_eligible && chamberSegmentation?.review_action === 'identify' && !chamberSegmentation?.area_ratios?.[chamberPair[0] === 'Left ventricle' ? 'LV/RV area ratio' : 'LA/RA area ratio'] && <p className="mt-2 text-sm text-amber-800">This mask still needs an authenticated class mapping review before the model can assign chamber measurements.</p>}
          {regions.length > 1 && !comparisonPanel && <p className="mt-2"><a className="text-teal-700 underline" href="#measure-panel">Select the source-labelled four-chamber panel above.</a></p>}
          <p className="mt-2">Automatic areas appear only after the model mask passes quality checks and its chamber mapping is confirmed. The paired contour tool below calculates both areas and their same-frame ratio now.</p>
          {contourReady && metadata && <FetalContours key={`pair-${image.id}-${definition.id}-${panel?.id || 'single'}`} image={image} metadata={metadata} panel={panel} anatomicalView="Four-chamber view" chamberPair={chamberPair} pairTitle={`Measure ${chamberPair[0]} and ${chamberPair[1]}`} onMeasurement={onMeasurement} onSaved={onSaved} onInvalidate={onInvalidate} />}
          {!contourReady && <p className="mt-2 text-slate-600"><a className="text-teal-700 underline" href="#measure-panel">Confirm a four-chamber panel first.</a></p>}
        </div>}
        {definition.id === 'ratio' && image && <div className="mt-3 text-sm">
          <p>Choose a confirmed four-chamber panel to run FOCUS, or trace heart and thorax boundaries in the annotation tool above.</p>
          {regions.length > 1 ? <details className="mt-2"><summary className="cursor-pointer font-medium">Choose a panel for FOCUS</summary><p className="my-2 text-slate-600">Only select a panel you have identified as a four-chamber view.</p><div className="flex flex-wrap gap-2">{regions.map((region) => <button key={region.id} type="button" className="secondary-button" disabled={busy} onClick={() => onSegment?.(region.id)}>Confirm panel {region.id} as four-chamber and segment</button>)}</div></details> : <p className="mt-2 text-slate-600">For a single image, select Four-chamber view above and use “Segment this single four-chamber frame”.</p>}
          {focus?.reference && <FocusDatasetComparison focus={focus} panel={regions.find(({ id }) => id === focus.region_id)} image={image} />}
          {focus && !focus.reference && focus.status !== 'Research inference complete' && <p role="status" className="mt-2 text-amber-800">FOCUS: {focus.status}{focus.reason ? ` · ${focus.reason}` : ''}</p>}
          {!focus?.reference && focus?.status === 'Research inference complete' && !focusHasRatio && <p role="status" className="mt-2 text-amber-800">FOCUS masks are not contained; no ratio is calculated. Review or trace the contours manually.</p>}
        </div>}
        {groups.size ? [...groups.entries()].map(([key, group]) => <div key={key}>
          {group.filter((row, index) => row.overlay && (!segmentationMatchesPanel || row.overlay !== chamberSegmentation?.pair_overlays?.[definition.id])
            && (row.points || index === 0)
            && group.findIndex((other) => other.overlay === row.overlay) === index).map((row) =>
            <img key={row.name} src={row.overlay}
              alt={row.points ? `${row.name} predicted landmark lines` : definition.id === 'ratio' ? 'Unverified FOCUS segmentation overlay' : 'Measurement overlay'}
              className="mt-3 max-h-56 max-w-full bg-black object-contain" />)}
          <ScientificBarChart title={definition.title} records={group} unit={group[0].unit} sourceImage={image} sourcePanel={regions.find(({ id }) => id === (group[0].region_id ?? group[0].panel_id))?.preview ? { url: regions.find(({ id }) => id === (group[0].region_id ?? group[0].panel_id)).preview } : null} />
          <p className="mt-1 text-xs text-slate-600">{[group[0].anatomical_view || 'View not recorded', group[0].cardiac_phase || 'Phase not recorded', group[0].method || 'Method not recorded', group[0].source].filter(Boolean).join(' · ')}</p>
          {definition.names.length > 1 && definition.names.filter((name) => !group.some((row) => row.name === name)).length > 0 && <p className="mt-1 text-xs text-slate-600">Additional comparable annotations may be needed for a full comparison.</p>}
        </div>) : !(definition.id === 'ratio' && focus?.reference) && <p className="mt-2 text-sm text-slate-600">{definition.needs} Use the annotation tools above to calculate a candidate.</p>}
        {landmarkOptions[definition.id] && landmarkTool(definition.id, landmarkOptions[definition.id])}
      </div>
    })}
  </div>
}
