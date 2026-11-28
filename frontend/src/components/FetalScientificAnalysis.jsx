import FetalSpectralTrace from './FetalSpectralTrace'
import FetalDicomCine from './FetalDicomCine'
import FetalContours from './FetalContours'
import FetalDopplerTools from './FetalDopplerTools'
import FetalReview from './FetalReview'
import FetalLandmarks from './FetalLandmarks'
import { useEffect, useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { mediaForContext } from '../api/mediaAssets'
import { Section } from './WorkspaceUI'

const screening = ['Abdominal situs', 'Four-chamber view', 'Left ventricular outflow tract (LVOT)', 'Right ventricular outflow tract (RVOT)', 'Three-vessel view', 'Three-vessel-and-trachea view (3VT)']
const extended = ['Five-chamber view', 'Aortic arch', 'Ductal arch', 'Bicaval view (SVC and IVC)', 'Pulmonary venous connections', 'Short-axis views', 'Systemic veins', 'Venae cavae']
const views = [...screening, ...extended]

export default function FetalScientificAnalysis({ assets, patientId, visitId, visits, selectedImageId, patients, onOpenImageVisit }) {
  const [classifications, setClassifications] = useState({})
  const [selected, setSelected] = useState('')
  const [analysis, setAnalysis] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const visit = visits.find((item) => String(item.id) === String(visitId))
  const isFetal = (visit?.scan_type || visit?.visit_type || '').toLowerCase() === 'fetal echo'
  const otherImages = assets.filter((item) => item.patient_id && item.visit_id && ((item.type || '').startsWith('image/') || item.isDicom) && (String(item.patient_id) !== String(patientId) || String(item.visit_id) !== String(visitId)))
  const images = mediaForContext(assets, patientId, visitId).filter((item) => (item.type || '').startsWith('image/') || item.isDicom)
  useEffect(() => {
    setSelected(''); setAnalysis(null); setClassifications({}); setError('')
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
    if (!selected) return
    let active = true
    setBusy(true); setError(''); setAnalysis(null)
    workspaceService.fetalAnalysis(selected).then((result) => result.data.montage?.version === 3 ? result : workspaceService.analyseFetalImage(selected)).then((result) => { if (active) setAnalysis(result.data) }).catch((err) => { if (active) setError(err.response?.data?.detail || 'Could not process this image.') }).finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [selected])
  const selectImage = async (id) => {
    if (!id || images.some((item) => String(item.id) === id)) { setSelected(id); return }
    const asset = otherImages.find((item) => String(item.id) === id)
    if (!asset) return
    try { setError(''); await onOpenImageVisit(asset) } catch (err) { setError(err.message || 'Could not open the image visit.') }
  }
  const saveClassification = async (value) => {
    try {
      const result = await workspaceService.classifyFetalImage(selected, value)
      setClassifications((current) => ({ ...current, [selected]: value }))
      setAnalysis(result.data); setError('')
    } catch { setError('Could not save the manual classification.') }
  }
  const image = images.find((item) => String(item.id) === selected)
  const available = images.map((item) => classifications[item.id])
  const regions = analysis?.montage?.regions || []
  return <div className="space-y-4">
    <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">Research prototype only. No validated model is available. Do not use these results for clinical decisions. Clinical validation and regulatory assessment are pending.</div>
    {!patientId || !visitId ? <p className="text-sm text-slate-600">Select a patient and visit to continue.</p> : !isFetal ? <p className="text-sm text-slate-600">Select a visit recorded as Fetal Echo to enable this research view.</p> : <>
      {!images.length && <p className="text-sm text-slate-600">No images are linked to this patient and visit. Import an image with this visit selected, or select the visit where it was uploaded.</p>}
      <Section title="Image and anatomical view" description="Manual labels are saved but have not been clinically verified.">
        <div className="grid gap-4 lg:grid-cols-2"><div><label className="field-label">Image<select className="field-control" value={selected} onChange={(event) => selectImage(event.target.value)}><option value="">Select an image</option><optgroup label="Current patient and visit">{images.map((item) => <option key={item.id} value={item.id}>{item.name} (#{item.id})</option>)}</optgroup>{otherImages.length > 0 && <optgroup label="Other visits — selecting switches patient and visit">{otherImages.map((item) => { const patient = patients.find((p) => String(p.id) === String(item.patient_id)); return <option key={item.id} value={item.id}>{item.name} (#{item.id}) — {patient?.patient_id || `Patient ${item.patient_id}`}, visit {item.visit_id}</option> })}</optgroup>}</select></label><div className="mt-3 flex min-h-48 items-center justify-center bg-slate-950">{image ? <img key={image.id} src={image.url} alt={`Original ultrasound: ${image.name}`} onError={(event) => { event.currentTarget.hidden = true; setError("The image preview could not be loaded. The original file may be unavailable or this DICOM format may not be supported.") }} className="max-h-96 object-contain" /> : <span className="text-sm text-slate-400">Original image</span>}</div></div>
        <div><label className="field-label">Manual anatomical view<select className="field-control" disabled={!image} value={classifications[selected] || ''} onChange={(event) => saveClassification(event.target.value)}><option value="">Unclassified</option>{views.map((view) => <option key={view}>{view}</option>)}</select></label><div className="mt-3 flex min-h-48 items-center justify-center bg-slate-100 p-4 text-center text-sm text-slate-600">Annotated image unavailable: segmentation model not configured.</div></div></div>
      </Section>
      {image && <p className="text-sm text-slate-600">{image.name} · {image.type || "Unknown format"} · {Math.round((image.size || 0) / 1024)} KB</p>}
      {image && analysis?.image_id === image.id && <FetalLandmarks key={image.id} image={image} metadata={analysis.metadata} />}
      {image && analysis?.image_id === image.id && <FetalContours key={image.id} image={image} metadata={analysis.metadata} />}
      {analysis?.montage?.focus?.overlay && <Section title="FOCUS research segmentation">
        <img className="max-h-96" src={analysis.montage.focus.overlay} alt="Cardiac region in red and thoracic region in green" />
        <p className="text-sm">{analysis.montage.focus.cardiothoracic_area_ratio == null ? 'Area ratio unavailable for these masks.' : `Cardiothoracic area ratio ${(analysis.montage.focus.cardiothoracic_area_ratio * 100).toFixed(1)}%`} · unverified</p>
      </Section>}
      {image && ['Run analysis again', ...(classifications[image.id] === 'Four-chamber view' ? ['Segment this single four-chamber frame'] : [])].map((label, index) =>
        <button key={label} className="secondary-button" disabled={busy} type="button" onClick={async () => {
          setBusy(true)
          setError('')
          try { setAnalysis((await workspaceService.analyseFetalImage(image.id, index === 1)).data) }
          catch (failure) { setError(failure.response?.data?.detail || 'Analysis failed.') }
          finally { setBusy(false) }
        }}>{label}</button>)}
      {analysis?.montage?.focus && !analysis.montage.focus.overlay && <p role="status" className="text-sm">FOCUS segmentation · {analysis.montage.focus.status}</p>}
      {image?.isDicom && <FetalDicomCine key={image.id} imageId={image.id} />}
      {image && analysis?.image_id === image.id && <FetalSpectralTrace key={image.id} image={image} metadata={analysis.metadata} />}
      {analysis?.metadata?.doppler_types?.length > 0 && <p className="text-sm">Doppler content from DICOM metadata · {analysis.metadata.doppler_types.join(', ')}</p>}
      {busy && <p className="text-sm text-slate-600">Processing image…</p>}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {analysis?.image_quality && <Section title="Technical image statistics" description="Statistics do not establish clinical image quality. Values are normalised within this image."><div className="grid gap-2 text-sm sm:grid-cols-2">{Object.entries(analysis.image_quality).filter(([key]) => key !== 'interpretation').map(([key, value]) => <p key={key}>{key.replaceAll('_', ' ')}: {typeof value === 'number' ? Number(value.toFixed(4)) : 'Unavailable'}</p>)}</div></Section>}
      {[['Screening views', screening], ['Comprehensive and additional views', extended]].map(([title, items]) => <Section key={title} title={title}>{items.map((view) => <p className="py-1 text-sm" key={view}>{view}: {available.includes(view) ? 'Manually labelled (unverified)' : regions.some((region) => region.view === view) ? 'Detected from image label (unverified)' : !analysis ? 'Analysis unavailable' : analysis.montage?.ocr_status?.startsWith('Unavailable') ? 'Analysis unavailable' : 'No readable label · Model unavailable'}</p>)}</Section>)}
      {regions.length > 0 && <Section title="Montage regions" description="Automatic regions and OCR are experimental and require review; a region may contain more than one view."><p className="mb-3 text-sm">{analysis.montage.model_status} · OCR: {analysis.montage.ocr_status} · {regions.length} candidate region(s)</p><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{regions.map((region) => <div key={region.id} className="rounded border p-2"><img src={region.preview} alt={`Detected region ${region.id}`} className="h-40 w-full bg-black object-contain"/><p className="mt-2 text-sm">Region {region.id}: {region.view || 'Uncertain'} · {region.method} · unverified</p>{region.classification?.scores && <details className="text-sm"><summary>Research scores · {region.classification.version}</summary><p>{region.classification.score_type || "Model scores"}</p>{Object.entries(region.classification.scores).sort((a,b) => b[1]-a[1]).map(([label, score]) => <p key={label}>{label}: {score.toFixed(3)}</p>)}</details>}{region.segmentation?.mask && <p className="text-sm">Research mask available · {region.segmentation.version}</p>}</div>)}</div></Section>}
      {analysis?.montage?.measurements?.length > 0 && <Section title="Printed measurements (OCR)">{analysis.montage.measurements.map((measurement, index) => <p key={index} className="text-sm">{measurement.name}: {measurement.value} {measurement.unit} — extracted from printed text, not independently measured; clinician verification required.</p>)}</Section>}
      {regions.length > 0 && <Section title="Research image statistics by region" description="Descriptive pixel statistics only; these do not establish clinical image quality.">{[['mean_brightness_normalized','Brightness'],['contrast_std_normalized','Contrast'],['laplacian_variance_normalized','Sharpness'],['texture_entropy_bits','Entropy'],['nonzero_pixel_fraction','Nonzero pixel fraction']].map(([key,label]) => <div className="mb-3 text-sm" key={key}><p className="font-semibold">{label}</p><DotPlot regions={regions} metric={key} /></div>)}</Section>}
      {image && <FetalDopplerTools key={image.id} />}
      {image && <FetalReview key={image.id} imageId={image.id} />}
      {['Cardiac Anatomy', 'Cardiac Development', 'Cardiac Function', 'Blood Circulation', 'Scientific Measurements', 'Scientific Graphs'].map((section) => <Section key={section} title={section}><p className="text-sm text-slate-600">{section === 'Scientific Graphs' ? 'Insufficient verified measurement data.' : section === 'Clinical Review' ? 'Clinical approval and report transfer are not yet available.' : ({
        'Cardiac Anatomy': 'Requires a trained segmentation model or reviewed anatomical landmarks.',
        'Cardiac Development': 'Requires calibrated dimensions and an applicable gestational age reference.',
        'Cardiac Function': 'Requires cine imaging with identifiable phases of the cardiac cycle.',
        'Blood Circulation': 'Requires a calibrated Doppler recording.',
        'Scientific Measurements': 'Printed values appear above when readable. Physical measurements require calibrated landmarks.',
      })[section]}</p></Section>)}
    </>}
  </div>
}

function DotPlot({ regions, metric }) {
  const values = regions.map((region) => region.statistics[metric]).filter((value) => typeof value === 'number' && Number.isFinite(value))
  if (!values.length) return <p>Insufficient data.</p>
  const max = Math.max(...values, 0.000001)
  return <div className="space-y-1">{regions.map((region) => {
    const value = region.statistics[metric]
    return <div key={region.id} className="flex items-center gap-2"><span className="w-16">Region {region.id}</span><div className="relative h-4 flex-1 rounded bg-slate-100">{typeof value === 'number' && <span className="absolute top-0 h-4 w-4 -translate-x-1/2 rounded-full bg-teal-600" style={{ left: `${Math.max(1, Math.min(99, value / max * 100))}%` }} />}</div><span className="w-14 text-right">{typeof value === 'number' ? value.toFixed(3) : 'N/A'}</span></div>
  })}</div>
}
