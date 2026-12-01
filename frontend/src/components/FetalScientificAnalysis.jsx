import FetalModelEvaluation from './FetalModelEvaluation'
import FetalScientificGraphs from './FetalScientificGraphs'
import FetalSpectralTrace from './FetalSpectralTrace'
import FetalDicomCine from './FetalDicomCine'
import FetalContours from './FetalContours'
import FetalReview from './FetalReview'
import FetalLandmarks from './FetalLandmarks'
import { useEffect, useRef, useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { mediaForContext } from '../api/mediaAssets'
import { Section } from './WorkspaceUI'

const screening = ['Abdominal situs', 'Four-chamber view', 'Left ventricular outflow tract (LVOT)', 'Right ventricular outflow tract (RVOT)', 'Three-vessel view', 'Three-vessel-and-trachea view (3VT)']
const extended = ['Five-chamber view', 'Abdominal view', 'Aortic arch', 'Ductal arch', 'Bicaval view (SVC and IVC)', 'Pulmonary venous connections', 'Short-axis views', 'Systemic veins', 'Venae cavae']
const views = [...screening, ...extended]

export default function FetalScientificAnalysis({ assets, patientId, visitId, visits, selectedImageId, patients, onOpenImageVisit }) {
  const [classifications, setClassifications] = useState({})
  const [selected, setSelected] = useState('')
  const [analysis, setAnalysis] = useState(null)
  const [busy, setBusy] = useState(false)
  const [measurements, setMeasurements] = useState([])
  const [ventricularRatio, setVentricularRatio] = useState(null)
  const [cineMeasurements, setCineMeasurements] = useState([])
  const [dopplerTrace, setDopplerTrace] = useState(null)
  const [panelId, setPanelId] = useState('')
  const [panelViews, setPanelViews] = useState({})
  const [panelToken, setPanelToken] = useState('')
  const [panelReason, setPanelReason] = useState('')
  const [panelReviews, setPanelReviews] = useState([])
  const [panelMessage, setPanelMessage] = useState('')
  const [reviewedHistory, setReviewedHistory] = useState(null)
  const [dataset, setDataset] = useState([])
  const [datasetError, setDatasetError] = useState('')
  const [datasetRevision, setDatasetRevision] = useState(0)
  const [contourResult, setContourResult] = useState(null)
  const [error, setError] = useState('')
  const segmentationRequest = useRef(0)
  const visit = visits.find((item) => String(item.id) === String(visitId))
  const isFetal = (visit?.scan_type || visit?.visit_type || '').toLowerCase() === 'fetal echo'
  const otherImages = assets.filter((item) => item.patient_id && item.visit_id && ((item.type || '').startsWith('image/') || item.isDicom) && (String(item.patient_id) !== String(patientId) || String(item.visit_id) !== String(visitId)))
  const images = mediaForContext(assets, patientId, visitId).filter((item) => (item.type || '').startsWith('image/') || item.isDicom)
  useEffect(() => {
    segmentationRequest.current += 1
    setSelected(''); setAnalysis(null); setClassifications({}); setMeasurements([]); setCineMeasurements([]); setDopplerTrace(null); setError('')
  }, [patientId, visitId])
  useEffect(() => {
    if (selectedImageId != null && images.some((item) => String(item.id) === String(selectedImageId))) setSelected(String(selectedImageId))
  }, [selectedImageId, patientId, visitId, assets])
  useEffect(() => {
    if (!isFetal || !patientId || !visitId) return
    let active = true
    Promise.all(images.map((item) => workspaceService.fetalAnalysis(item.id).catch(() => null))).then((results) => {
      if (active) setClassifications(Object.fromEntries(results.filter(Boolean).map((result) => [result.data.image_id, result.data.classification.manual_view])))
    })
    return () => { active = false }
  }, [assets, patientId, visitId, isFetal])
  useEffect(() => {
    segmentationRequest.current += 1
    setReviewedHistory(null)
    setDataset([]); setDatasetError('')
    if (!selected) {
      setBusy(false)
      setAnalysis(null); setMeasurements([]); setCineMeasurements([]); setDopplerTrace(null); setContourResult(null)
      return
    }
    let active = true
    setBusy(true); setError(''); setAnalysis(null); setMeasurements([]); setCineMeasurements([]); setDopplerTrace(null); setPanelId(''); setPanelViews({}); setPanelReviews([]); setPanelMessage(''); setContourResult(null)
    workspaceService.fetalAnalysis(selected).then((result) => result.data.montage?.version === 6 ? result : workspaceService.analyseFetalImage(selected)).then(async (result) => {
      if (!active) return
      setAnalysis(result.data)
      const montage = result.data.montage
      const savedChamber = montage?.confirmed_four_chamber || montage?.chamber_segmentation
      if (savedChamber?.region_id != null) {
        setPanelId(String(savedChamber.region_id))
        setPanelViews((current) => ({ ...current, [savedChamber.region_id]: 'Four-chamber view' }))
      }
      if (montage?.focus?.status === 'Outdated inference') {
        const singleFrame = montage.focus.region_id == null
          && result.data.classification?.manual_view === 'Four-chamber view'
          && (montage.regions?.length ?? 0) <= 1
        const fresh = await workspaceService.analyseFetalImage(selected, singleFrame)
        if (active) setAnalysis(fresh.data)
      }
    }).catch((err) => { if (active) setError(err.response?.data?.detail || 'Could not process this image.') }).finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [selected])
  useEffect(() => {
    if (!selected) return
    let active = true
    workspaceService.fetalDataset(selected).then((result) => {
      if (active) { setDataset(result.data || []); setDatasetError('') }
    }).catch(() => { if (active) setDatasetError('Saved measurements could not be loaded.') })
    return () => { active = false }
  }, [selected, reviewedHistory, datasetRevision])
  const selectImage = async (id) => {
    if (!id || images.some((item) => String(item.id) === id)) { setSelected(id); return }
    const asset = otherImages.find((item) => String(item.id) === id)
    if (!asset) return
    try { setError(''); await onOpenImageVisit(asset) } catch (err) { setError(err.message || 'Could not open the image visit.') }
  }
  const addMeasurement = (measurement) => setMeasurements((current) => [...current.filter((item) =>
    !(item.name === measurement.name && item.image_id === measurement.image_id && item.region_id === measurement.region_id
      && item.cardiac_phase === measurement.cardiac_phase)), measurement])
  const saveClassification = async (value) => {
    try {
      const result = await workspaceService.classifyFetalImage(selected, value)
      setClassifications((current) => ({ ...current, [selected]: value }))
      setAnalysis(result.data); setError('')
    } catch { setError('Could not save the manual classification.') }
  }
  const segmentRegion = async (regionId) => {
    const requestId = ++segmentationRequest.current
    const targetImageId = image?.id
    if (!targetImageId) return
    setBusy(true)
    setError('')
    try {
      setPanelId(String(regionId))
      setPanelViews((current) => ({ ...current, [regionId]: 'Four-chamber view' }))
      setMeasurements([]); setContourResult(null)
      setAnalysis((current) => String(current?.image_id) === String(targetImageId)
        ? { ...current, montage: { ...current.montage, chamber_segmentation: null, focus: null } }
        : current)
      const result = await workspaceService.analyseFetalImage(targetImageId, true, regionId)
      if (String(targetImageId) === String(selected) && segmentationRequest.current === requestId) setAnalysis(result.data)
      if (String(targetImageId) === String(selected) && segmentationRequest.current === requestId
          && !result.data?.montage?.chamber_segmentation) {
        setError('The running backend does not include chamber segmentation. Restart it using run-fetal-research.sh --noncommercial-research, then analyse the panel again.')
      }
    } catch (failure) {
      if (String(targetImageId) === String(selected) && segmentationRequest.current === requestId) {
        setError(failure.response?.data?.detail || 'FOCUS segmentation failed.')
      }
    } finally {
      if (segmentationRequest.current === requestId) setBusy(false)
    }
  }
  const image = images.find((item) => String(item.id) === selected)
  const regions = analysis?.montage?.regions || []
  const selectedPanel = regions.find((region) => String(region.id) === panelId)
  const selectedAnatomicalView = panelViews[panelId] || classifications[image?.id] || selectedPanel?.view || ''
  const loadPanelReviews = async () => {
    try {
      const history = (await workspaceService.fetalPanelReviews(image.id, panelToken)).data
      setPanelReviews(history)
      setPanelMessage('Panel review history loaded.')
    } catch (failure) { setPanelMessage(failure.response?.data?.detail || 'Could not load panel reviews.') }
  }
  const savePanelReview = async () => {
    try {
      await workspaceService.saveFetalPanelReview(image.id, selectedPanel.id, { view: panelViews[panelId], reason: panelReason }, panelToken)
      await loadPanelReviews()
    } catch (failure) { setPanelMessage(failure.response?.data?.detail || 'Could not save panel review.') }
  }
  const leftVentricle = measurements.find((item) => item.name === 'Left ventricular dimension')
  const rightVentricle = measurements.find((item) => item.name === 'Right ventricular dimension')
  const comparableVentricles = leftVentricle && rightVentricle
    && leftVentricle.unit === 'mm' && rightVentricle.unit === 'mm'
    && leftVentricle.calibration && rightVentricle.calibration
    && leftVentricle.image_id === rightVentricle.image_id
    && leftVentricle.region_id === rightVentricle.region_id
    && leftVentricle.anatomical_view === rightVentricle.anatomical_view
    && JSON.stringify(leftVentricle.calibration) === JSON.stringify(rightVentricle.calibration)
  const ocrMeasurements = analysis?.measurements?.length ? analysis.measurements : analysis?.montage?.measurements || []
  const axisMeasurement = ocrMeasurements.find((item) => item.name === 'Cardiac axis')
  const hasAxisObservation = Number.isFinite(axisMeasurement?.value) && axisMeasurement.value >= 0 && axisMeasurement.value <= 180
  const hasAxisReference = Number.isFinite(axisMeasurement?.value) && Number.isFinite(axisMeasurement?.reference_min) && Number.isFinite(axisMeasurement?.reference_max) && axisMeasurement.reference_min >= 0 && axisMeasurement.reference_min < axisMeasurement.reference_max && axisMeasurement.reference_max <= 180
  const chartMeasurements = [...measurements, ...ocrMeasurements.filter((item) => !measurements.some((manual) => manual.name === item.name)), ...cineMeasurements]
  const history = reviewedHistory?.imageId === image?.id ? reviewedHistory?.data : null
  const savedEntries = history?.measurements || []
  const supersededIds = new Set(savedEntries.map((entry) => entry.supersedes).filter(Boolean))
  const decisions = new Map((history?.reviews || []).map((entry) => [entry.measurement_id, entry]))
  const savedMeasurements = savedEntries.filter((entry) => entry.measurement_id && !supersededIds.has(entry.measurement_id)).map((entry) => {
    const decision = decisions.get(entry.measurement_id)
    return { ...entry.result, measurement_id: entry.measurement_id, decision, verified: decision?.state === 'approved' }
  })
  const focus = analysis?.montage?.focus
  const focusCandidates = focus && Number.isFinite(focus.cardiothoracic_area_ratio)
    ? [{ name: 'Cardiothoracic area ratio', value: focus.cardiothoracic_area_ratio * 100, unit: '%', model_candidate: true, source: `FOCUS ${focus.version} · unverified segmentation`, anatomical_view: `Panel ${focus.region_id} · four-chamber candidate`, method: 'segmentation area ratio', verified: false, overlay: focus.overlay }]
    : []
  const focusMeasurements = focus?.reference ? [
    ...(focus.calibrated_areas ? [
      { name: 'Cardiac area (FOCUS mask)', value: focus.calibrated_areas.cardiac_area_mm2, unit: 'mm²', source: `FOCUS ${focus.version}`, anatomical_view: `Panel ${focus.region_id}`, method: 'calibrated predicted mask area', calibration: true, verified: false },
      { name: 'Thoracic area (FOCUS mask)', value: focus.calibrated_areas.thoracic_area_mm2, unit: 'mm²', source: `FOCUS ${focus.version}`, anatomical_view: `Panel ${focus.region_id}`, method: 'calibrated predicted mask area', calibration: true, verified: false },
    ] : []),
    ...(focusCandidates.length ? focusCandidates : []),
  ].map((item) => ({ ...item, quality_flags: focus.flags || [] })) : []
  const chamberSegmentation = String(analysis?.image_id) === String(image?.id) ? analysis?.montage?.chamber_segmentation : null
  const chamberContextMatches = Boolean(chamberSegmentation && (chamberSegmentation.region_id != null
    ? String(chamberSegmentation.region_id) === String(panelId)
    : regions.length <= 1 && selectedAnatomicalView === 'Four-chamber view'))
  const chamberQualityPassed = chamberContextMatches && chamberSegmentation?.quality_control?.measurements_eligible === true
    && chamberSegmentation?.review_action !== 'reject'
  const chamberMappingConfirmed = chamberSegmentation?.review_action === 'identify'
    || (chamberSegmentation?.mapping_locked === true && chamberSegmentation?.mapping_verified === true)
  const chamberAreas = chamberSegmentation?.calibrated_areas_mm2
  const chamberPixelAreas = chamberSegmentation?.anatomical_pixel_counts
  const chamberOverlayFor = (name) => chamberSegmentation?.pair_overlays?.[
    name === 'Left atrium area' || name === 'Right atrium area' || name === 'LA/RA area ratio'
      ? 'atrial-area' : 'ventricular-area'
  ]
  const chamberCandidates = chamberQualityPassed && chamberMappingConfirmed ? [
    ...(chamberAreas
    ? Object.entries(chamberAreas).map(([structure, value]) => ({
      name: `${structure} area`, structure, value, unit: 'mm²', calibration: true,
      image_id: image?.id, region_id: chamberSegmentation.region_id, anatomical_view: 'Four-chamber view',
      method: `${chamberSegmentation.model_name || 'DPC-MSGATNet'} segmented area`, source: chamberSegmentation.version,
      model_candidate: true, verified: false, overlay: chamberOverlayFor(`${structure} area`),
      mask_id: chamberSegmentation.mask_id,
    }))
    : Object.entries(chamberPixelAreas || {}).map(([structure, value]) => ({
        name: `${structure} area`, structure, value, unit: 'pixels²', research_candidate: true,
        image_id: image?.id, region_id: chamberSegmentation.region_id, anatomical_view: 'Four-chamber view',
        method: `${chamberSegmentation.model_name || 'DPC-MSGATNet'} segmented pixel area`,
        source: chamberSegmentation.version, model_candidate: true, verified: false,
        overlay: chamberOverlayFor(`${structure} area`), mask_id: chamberSegmentation.mask_id,
        annotation_coordinates: chamberSegmentation.label_map ? { label_map: chamberSegmentation.label_map } : undefined,
      }))),
      ...Object.entries(chamberSegmentation?.area_ratios || {}).map(([name, value]) => ({
        name, value, unit: 'ratio', image_id: image?.id,
        region_id: chamberSegmentation.region_id, anatomical_view: 'Four-chamber view',
        method: `${chamberSegmentation.model_name || 'DPC-MSGATNet'} same-frame area ratio`, source: chamberSegmentation.version,
        model_candidate: true, verified: false, overlay: chamberOverlayFor(name),
        mask_id: chamberSegmentation.mask_id,
        annotation_coordinates: chamberSegmentation.label_map ? { label_map: chamberSegmentation.label_map } : undefined,
      })),
    ] : []
  const automaticLandmarks = String(analysis?.image_id) === String(image?.id)
    ? analysis?.montage?.landmark_predictions || []
    : []
  const reportRows = [...chartMeasurements, ...focusMeasurements, ...chamberCandidates, ...automaticLandmarks, ...savedMeasurements,
    ...dataset.filter((row) => row.measurement_id && !savedMeasurements.some((saved) => saved.measurement_id === row.measurement_id))
      .map((row) => ({ ...row, decision: ['approved', 'rejected'].includes(row.verification_status)
        ? { state: row.verification_status, reviewer: row.reviewer, timestamp: row.reviewed_at } : undefined })),
  ]
  const anatomicalMeasurements = chartMeasurements.filter((item) => item.unit !== 'pixels²' && ['Cardiac area', 'Thoracic area', 'Cardiothoracic area ratio', 'Left ventricular dimension', 'Right ventricular dimension'].includes(item.name))
  const developmentMeasurements = chartMeasurements.filter((item) => item.unit === 'mm')
  useEffect(() => {
    if (!image?.id || !comparableVentricles) { setVentricularRatio(null); return }
    let active = true
    workspaceService.fetalVentricularRatio(image.id, leftVentricle.value, rightVentricle.value)
      .then((result) => { if (active) setVentricularRatio(result.data) })
      .catch(() => { if (active) setVentricularRatio(null) })
    return () => { active = false }
  }, [image?.id, leftVentricle, rightVentricle, comparableVentricles])
  return <div className="space-y-4">
    <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">Research prototype only. Research models are available but are not clinically validated. Do not use these results for clinical decisions. Clinical validation and regulatory assessment are pending.</div>
    {!patientId || !visitId ? <p className="text-sm text-slate-600">Select a patient and visit to continue.</p> : !isFetal ? <p className="text-sm text-slate-600">Select a visit recorded as Fetal Echo to enable this research view.</p> : <>
      {!images.length && <p className="text-sm text-slate-600">No images are linked to this patient and visit. Import an image with this visit selected, or select the visit where it was uploaded.</p>}
      <Section title="Image and anatomical view" description="Manual labels are saved but have not been clinically verified.">
        <div className="grid gap-4 lg:grid-cols-2"><div><label className="field-label">Image<select className="field-control" value={selected} onChange={(event) => selectImage(event.target.value)}><option value="">Select an image</option><optgroup label="Current patient and visit">{images.map((item) => <option key={item.id} value={item.id}>{item.name} (#{item.id})</option>)}</optgroup>{otherImages.length > 0 && <optgroup label="Other visits — selecting switches patient and visit">{otherImages.map((item) => { const patient = patients.find((p) => String(p.id) === String(item.patient_id)); return <option key={item.id} value={item.id}>{item.name} (#{item.id}) — {patient?.patient_id || `Patient ${item.patient_id}`}, visit {item.visit_id}</option> })}</optgroup>}</select></label><div className="mt-3 flex min-h-48 items-center justify-center bg-slate-950">{image ? <img key={image.id} src={image.url} alt={`Original ultrasound: ${image.name}`} onError={(event) => { event.currentTarget.hidden = true; setError("The image preview could not be loaded. The original file may be unavailable or this DICOM format may not be supported.") }} className="max-h-96 object-contain" /> : <span className="text-sm text-slate-400">Original image</span>}</div></div>
        <div><label className="field-label">Manual anatomical view<select className="field-control" disabled={!image} value={classifications[selected] || ''} onChange={(event) => saveClassification(event.target.value)}><option value="">Unclassified</option>{views.map((view) => <option key={view}>{view}</option>)}</select></label><div className="mt-3 flex min-h-48 items-center justify-center bg-slate-100 p-4 text-center text-sm text-slate-600">{analysis?.montage?.focus?.overlay ? <img src={analysis.montage.focus.overlay} alt="FOCUS segmentation overlay" className="max-h-96 object-contain" /> : "Confirm a single four-chamber view and run segmentation to view the overlay."}</div></div></div>
      </Section>
      {image && <p className="text-sm text-slate-600">{image.name} · {image.type || "Unknown format"} · {Math.round((image.size || 0) / 1024)} KB</p>}
      {regions.length > 1 && <details id="measure-panel" className="rounded-lg border border-slate-200 bg-white p-4"><summary className="cursor-pointer font-semibold">Measure an image panel</summary><p className="my-2 text-sm text-slate-600">Choose the view you want to annotate. Measurements use this panel's original image coordinates.</p><label className="field-label">Panel<select className="field-control" value={panelId} onChange={(event) => { segmentationRequest.current += 1; setBusy(false); setPanelId(event.target.value); setMeasurements([]); setContourResult(null); setAnalysis((current) => current?.image_id === image?.id ? { ...current, montage: { ...current.montage, chamber_segmentation: null, focus: null } } : current) }}><option value="">Select a panel</option>{regions.map((region) => <option key={region.id} value={region.id}>Panel {region.id} · {region.view || 'label uncertain'}</option>)}</select></label>{selectedPanel && <><img src={selectedPanel.preview} alt={`Selected panel ${selectedPanel.id}`} className="mt-2 max-h-48 bg-black"/><label className="field-label">Confirm or correct anatomical view<select className="field-control" value={panelViews[panelId] || ''} onChange={(event) => { setPanelViews({ ...panelViews, [panelId]: event.target.value }); setMeasurements([]); setContourResult(null); if (event.target.value === 'Four-chamber view' && selectedPanel) segmentRegion(selectedPanel.id) }}><option value="">Select a view</option>{views.map((view) => <option key={view}>{view}</option>)}</select></label><p className="text-sm">Four-chamber confirmation is saved with the analysis. Other view selections apply to this session.</p></>}</details>}
      {selectedPanel && <Section title="Panel review"><label className="field-label">Review credential<input className="field-control" type="password" autoComplete="off" value={panelToken} onChange={(event) => setPanelToken(event.target.value)} /></label><label className="field-label">Review reason<input className="field-control" value={panelReason} onChange={(event) => setPanelReason(event.target.value)} /></label><div className="flex gap-2"><button type="button" className="secondary-button" disabled={!panelToken} onClick={loadPanelReviews}>Load panel history</button><button type="button" className="secondary-button" disabled={!panelToken || !panelReason.trim() || !panelViews[panelId]} onClick={savePanelReview}>Save panel review</button></div><p role="status" className="text-sm">{panelMessage}</p>{panelReviews.filter((review) => review.region_id === selectedPanel.id && JSON.stringify(review.bounds) === JSON.stringify(selectedPanel.bounds)).map((review, index) => <p key={index} className="text-sm">{review.view} · {review.reviewer} · {review.timestamp} · {review.reason}</p>)}</Section>}
      {image && analysis?.image_id === image.id && analysis.metadata?.width > 0 && (regions.length <= 1 || (selectedPanel && selectedAnatomicalView)) && <FetalLandmarks key={`axis-landmark-${image.id}-${panelId}`} image={image} metadata={analysis.metadata} panel={selectedPanel} anatomicalView={selectedAnatomicalView} allowedLabels={['Cardiac axis angle']} onMeasurement={addMeasurement} onSaved={() => setDatasetRevision((value) => value + 1)} onInvalidate={(name) => setMeasurements((current) => current.filter((item) => item.name !== name))} />}
      {image && analysis?.image_id === image.id && (regions.length <= 1 || (selectedPanel && panelViews[panelId] === 'Four-chamber view')) && <div id="chamber-contours"><FetalContours key={`contours-${image.id}-${panelId}-${panelViews[panelId] || ''}`} image={image} metadata={analysis.metadata} panel={selectedPanel || (regions.length === 1 ? regions[0] : null)} anatomicalView={panelViews[panelId] || classifications[image.id] || ''} onMeasurement={addMeasurement} onSaved={() => setDatasetRevision((value) => value + 1)} onResult={setContourResult} onInvalidate={(name) => { if (!name || name === 'heart area' || name === 'thorax area') { setContourResult(null); setMeasurements((current) => current.filter((item) => !['Cardiac area', 'Thoracic area', 'Cardiothoracic area ratio'].includes(item.name))) } else setMeasurements((current) => current.filter((item) => item.name !== name)) }} /></div>}
      {image && ['Run analysis again', ...(classifications[image.id] === 'Four-chamber view' && regions.length <= 1 ? ['Segment this single four-chamber frame'] : [])].map((label, index) =>
        <button key={label} className="secondary-button" disabled={busy} type="button" onClick={async () => {
          const request = ++segmentationRequest.current
          setBusy(true)
          setError('')
          try {
            const result = await workspaceService.analyseFetalImage(image.id, index === 1)
            if (segmentationRequest.current === request) setAnalysis(result.data)
          } catch (failure) {
            if (segmentationRequest.current === request) setError(failure.response?.data?.detail || 'Analysis failed.')
          } finally {
            if (segmentationRequest.current === request) setBusy(false)
          }
        }}>{label}</button>)}
      {analysis?.montage?.focus && !analysis.montage.focus.overlay && <p role="status" className="text-sm">FOCUS segmentation · {analysis.montage.focus.status}</p>}
      {analysis?.montage?.focus?.overlay && <p role="status" className="text-sm text-amber-800">FOCUS U-Net research mask · {analysis.montage.focus.measurement_units}. Confirm the selected region and mask with a clinician; these measurements are not calibrated clinical values.{analysis.montage.focus.mask_relationship === 'not contained' ? ' The cardiac mask extends outside the thoracic mask, so the area ratio is withheld.' : ''}</p>}
      {image?.isDicom && <FetalDicomCine key={`cine-${image.id}`} imageId={image.id} onAnalysis={(result) => setCineMeasurements(result.measurements || [])} />}
      {image && analysis?.image_id === image.id && <FetalSpectralTrace key={`spectral-${image.id}`} image={image} metadata={analysis.metadata} onResult={setDopplerTrace} />}
      {analysis?.metadata?.doppler_types?.length > 0 && <p className="text-sm">Doppler content from DICOM metadata · {analysis.metadata.doppler_types.join(', ')}</p>}
      {busy && <p className="text-sm text-slate-600">Processing image…</p>}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {regions.length > 0 && <Section title="Montage regions" description="Source image text is shown separately from AI predictions. OCR labels and research scores are unverified; predictions are not clinical labels."><p className="mb-3 text-sm">{analysis.montage.model_status} · OCR: {analysis.montage.ocr_status} · {regions.length} candidate region(s)</p><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{regions.map((region) => {
        const reviewed = panelReviews.filter((review) => review.region_id === region.id && JSON.stringify(review.bounds) === JSON.stringify(region.bounds)).at(-1)
        const prediction = region.classification?.status === 'Research inference complete' && region.classification?.scores
          ? Object.entries(region.classification.scores).filter(([, score]) => Number.isFinite(score)).sort((a, b) => b[1] - a[1])[0]
          : null
        const label = reviewed?.view || region.view || prediction?.[0] || 'View unavailable'
        const source = reviewed ? 'Clinician-reviewed label' : region.view ? 'Source label OCR · unverified' : prediction ? 'AI prediction · unverified' : 'No readable label or model prediction'
        return <div key={region.id} className="rounded border p-2"><p className="mb-2 text-center text-sm font-semibold">{region.id}. {label}</p><img src={region.preview} alt={`Source image panel ${region.id}`} className="h-40 w-full bg-black object-contain"/><p className="mt-2 text-xs">{source}</p>{region.ocr_text && <details className="text-sm"><summary>Source text detected in panel</summary><p className="whitespace-pre-wrap">{region.ocr_text}</p></details>}{prediction && <details className="text-sm"><summary>AI predictions · {region.classification?.model || 'FetalCLIP'} research scores</summary><p>Model scores require review and are not clinical conclusions.</p>{Object.entries(region.classification.scores).sort((a,b) => b[1]-a[1]).map(([name, score]) => <p key={name}>{name}: {score.toFixed(3)}</p>)}</details>}{region.segmentation?.mask && <p className="text-sm">FOCUS candidate mask · unreviewed; excluded from anatomical measurements.</p>}<button type="button" className="secondary-button mt-2" disabled={busy || !image} onClick={() => segmentRegion(region.id)}>Confirm region as a single four-chamber frame and segment</button></div>
      })}</div></Section>}
      {anatomicalMeasurements.length > 0 && <Section title="Cardiac Anatomy">{anatomicalMeasurements.map((item) => <p key={item.name} className="text-sm">{item.name}: {item.value.toFixed(2)} {item.unit} · {item.source || 'manual annotation'} · {item.verified ? 'reviewed' : 'unverified; clinician verification required'}</p>)}</Section>}
      {developmentMeasurements.length > 0 && <Section title="Cardiac Development"><p className="text-sm">Calibrated dimensions: {developmentMeasurements.map((item) => `${item.name} ${item.value.toFixed(2)} mm (${item.source || 'manual annotation'}, unverified)`).join('; ')}. No clinician-approved gestational reference is configured, so no Z-score or development category is reported.</p></Section>}
      {(cineMeasurements.length > 0 || analysis?.metadata?.cine) && <Section title="Cardiac Function">{cineMeasurements.length ? cineMeasurements.map((item) => <p key={item.name} className="text-sm">{item.name}: {item.value.toFixed(1)} {item.unit} · {item.source} · unverified; clinician verification required</p>) : <p className="text-sm text-slate-600">DICOM cine: {analysis.metadata.cine.frame_count} frames{analysis.metadata.cine.timing_source ? `, timed by ${analysis.metadata.cine.timing_source}` : ', no usable timestamps'}. Mark beats or measured dimensions at cardiac phases to calculate.</p>}</Section>}
      {(dopplerTrace || analysis?.metadata?.doppler_types?.length > 0) && <Section title="Blood Circulation">{dopplerTrace ? <><p className="text-sm">Doppler data: {analysis.metadata.doppler_types?.join(', ') || 'calibrated spectral region'} · source: {dopplerTrace.source} · unverified.</p><p className="text-sm">Peak sampled velocity: {dopplerTrace.peak_sampled_velocity.toFixed(2)} cm/s · terminal velocity: {dopplerTrace.terminal_sample_velocity.toFixed(2)} cm/s · mean envelope velocity: {dopplerTrace.mean_sampled_envelope_velocity.toFixed(2)} cm/s.</p></> : <p className="text-sm text-slate-600">DICOM Doppler data: {analysis.metadata.doppler_types.join(', ')}. Trace a calibrated waveform to calculate flow velocities.</p>}</Section>}
      <FetalModelEvaluation />
      <Section title="Scientific Measurements">
        {image && <p className="mb-2 text-sm text-slate-600">Load saved evidence in <a className="text-teal-700 underline" href="#fetal-measurement-review">Cardiologist review</a> to see individual decisions here.</p>}
        {image && <p className="mb-2 text-sm"><a className="text-teal-700 underline" href={workspaceService.fetalDatasetCsv(image.id)}>Export saved analysis measurements as CSV</a> · Current unsaved annotations are not included.</p>}
        {reportRows.some((item) => item.unit !== 'pixels²') ? <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b border-slate-200 text-slate-600"><th className="py-2">Measurement / source</th><th>Value</th><th>View / phase</th><th>Method / source</th><th>Calibration</th><th>Verification</th></tr></thead><tbody>{reportRows.filter((item) => item.unit !== 'pixels²').map((item, index) => { const sourceOnly = item.name === 'Cardiac axis' && String(item.source || '').toLowerCase().includes('ocr'); return <tr className="border-b border-slate-100" key={`${item.name}-${index}`}><td className="py-2 font-medium">{sourceOnly ? 'Source-reported cardiac axis (OCR)' : item.name}</td><td>{Number(item.value).toFixed(2)} {item.unit}</td><td>{[item.anatomical_view, item.cardiac_phase].filter(Boolean).join(' · ') || 'Not specified'}</td><td>{item.source || 'Manual annotation'}</td><td>{item.calibration ? 'DICOM region' : item.unit === 'ratio' || item.unit === '%' || item.unit === 'degrees' ? 'Not required for ratio / angle' : 'Not supplied'}</td><td>{sourceOnly ? 'Source text · unverified' : item.decision ? <>{item.decision.state === 'approved' ? 'Approved' : 'Rejected'}<br/><span className="text-xs text-slate-600">{item.decision.reviewer} · {item.decision.timestamp}</span></> : item.quality_flags?.length ? `Unverified · ${item.quality_flags.join(' ')}` : item.verified ? 'Reviewed' : item.measurement_id ? 'Awaiting review' : 'Unverified'}</td></tr> })}</tbody></table></div> : <p className="text-sm text-slate-600">No eligible scientific measurements. Physical areas and distances need valid calibration; uncalibrated pixel areas are kept out of the primary results.</p>}
        {hasAxisReference && <p className="text-sm">Source image prints {axisMeasurement.reference_min}°–{axisMeasurement.reference_max}°; protocol applicability is not established. OCR requires clinician verification.</p>}
        {ventricularRatio && <p className="text-sm">{ventricularRatio.name}: {ventricularRatio.value.toFixed(2)} · {ventricularRatio.source} · unverified.</p>}
        {contourResult && image && <details className="mt-3"><summary className="cursor-pointer text-sm font-medium">View current contour evidence</summary><p className="my-2 text-xs text-slate-600">Heart boundary: teal · Thoracic boundary: amber · Manual tracing · unverified</p><div className="relative inline-block max-w-full"><img src={image.url} alt="Source image for current cardiac and thoracic contours" className="block max-h-96 max-w-full"/><svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${analysis.metadata.width} ${analysis.metadata.height}`} preserveAspectRatio="none">{Object.entries(contourResult.contours).map(([name, points]) => <polygon key={name} points={points.map((point) => point.join(',')).join(' ')} fill="none" stroke={name === 'heart' ? '#2dd4bf' : '#fbbf24'} strokeWidth="2" vectorEffect="non-scaling-stroke" />)}</svg></div><p className="mt-2 text-sm">Cardiac and thoracic areas and area ratio are shown above as unreviewed annotations.{!contourResult.calibration && ' Pixel areas are uncalibrated research values.'}</p></details>}
      </Section>
      <Section title="Scientific Graphs">
        {datasetError && <p role="alert" className="text-sm text-red-700">{datasetError}</p>}
        <FetalScientificGraphs onInvalidate={(name) => setMeasurements((current) => current.filter((item) => item.name !== name))} image={image} metadata={analysis?.metadata} panel={selectedPanel} anatomicalView={selectedAnatomicalView} onMeasurement={addMeasurement} onSaved={() => setDatasetRevision((value) => value + 1)} axis={axisMeasurement} regions={regions} contourReady={Boolean(image && analysis?.image_id === image.id && ((selectedPanel || regions.length <= 1) && selectedAnatomicalView === 'Four-chamber view'))} focus={focus} chamberSegmentation={analysis?.montage?.chamber_segmentation} busy={busy} onSegment={segmentRegion} onChamberReviewed={(review) => {
          setAnalysis((current) => current?.montage?.chamber_segmentation === chamberSegmentation
            ? { ...current, montage: { ...current.montage, chamber_segmentation: {
              ...chamberSegmentation,
              ...review,
              review_action: review.action,
            } } }
            : current)
          setDatasetRevision((value) => value + 1)
        }} records={[...automaticLandmarks, 
          ...dataset.filter((row) => row.measurement_id).map((row) => ({ ...row, decision: row.verification_status === 'rejected' ? { state: 'rejected' } : undefined })), ...focusCandidates,
          ...measurements.filter((candidate) => !dataset.some((saved) => saved.measurement_id &&
            (candidate.measurement_id
              ? saved.measurement_id === candidate.measurement_id
              : saved.name === candidate.name && saved.value === candidate.value && saved.unit === candidate.unit
                && String(saved.image_id) === String(candidate.image_id)
                && (saved.panel_id ?? null) === (candidate.region_id ?? null)
                && (saved.frame_id ?? null) === (candidate.frame_id ?? null)
                && (saved.cardiac_phase ?? null) === (candidate.cardiac_phase ?? null)
                && saved.source === candidate.source
                && JSON.stringify(saved.annotation_coordinates) === JSON.stringify(candidate.points || candidate.contours || null))
          )),
          ...chamberCandidates,
        ]} />
      </Section>
      {image && <div id="fetal-measurement-review"><FetalReview key={`review-${image.id}`} imageId={image.id} imageUrl={image.url} metadata={analysis?.metadata} onMeasurementHistory={(imageId, data) => setReviewedHistory({ imageId, data })} /></div>}
    </>}
  </div>
}
