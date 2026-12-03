import { useEffect, useMemo, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { Activity, FileUp } from 'lucide-react'
import { fetalGrowthService } from '../api/fetalGrowthService'
import FetalOverview from '../components/FetalOverview'
import FetalCardiacAnalysis from '../components/FetalCardiacAnalysis'
import FetalGrowthCharts from '../components/FetalGrowthCharts'
import FetalMedicalSummary from '../components/FetalMedicalSummary'
import { buildFetalReportPreview } from '../components/fetalReportPreview'

const tabs = ['Overview', 'Cardiac Analysis', 'Medical Findings', 'Growth and Biometry']

function examinationLabel(examination) {
  const date = examination.examination_date || 'Date unavailable'
  const age = examination.gestational_weeks != null
    ? ` · ${examination.gestational_weeks}${examination.gestational_days != null ? `+${examination.gestational_days}` : ''} weeks`
    : ''
  return `${date}${age} · ${examination.documents?.join(', ') || `${examination.measurement_count} measurement(s)`}`
}

export default function FetalGrowthAnalysis() {
  const { patientId } = useParams()
  return <PatientFetalGrowthAnalysis key={patientId} patientId={patientId} />
}

function PatientFetalGrowthAnalysis({ patientId }) {
  const [searchParams] = useSearchParams()
  const [pregnancies, setPregnancies] = useState([])
  const [pregnancyId, setPregnancyId] = useState('')
  const requestedPregnancyId = searchParams.get('pregnancyId')
  const [fetusId, setFetusId] = useState('')
  const [selectedExamination, setSelectedExamination] = useState('')
  const [activeTab, setActiveTab] = useState('Overview')
  const [files, setFiles] = useState([])
  const [analysisPreview, setAnalysisPreview] = useState([])
  const [previewIndex, setPreviewIndex] = useState(0)
  const [previewExam, setPreviewExam] = useState('')
  const [measurements, setMeasurements] = useState([])
  const [documents, setDocuments] = useState([])
  const [analysisData, setAnalysisData] = useState(null)
  const [status, setStatus] = useState('')
  const [loading, setLoading] = useState(false)
  const [selectionOpen, setSelectionOpen] = useState(false)

  useEffect(() => {
    let active = true
    fetalGrowthService.getPregnancies(patientId).then((result) => {
      if (!active) return
      const available = result.data || []
      setPregnancies(available)
      const requested = available.find((pregnancy) => String(pregnancy.id) === requestedPregnancyId)
      if (requested) {
        setPregnancyId(String(requested.id))
        setFetusId(String(requested.fetus_id))
      } else if (requestedPregnancyId) {
        setPregnancyId('')
        setStatus('The linked record is unavailable. You can still analyse a PDF.')
      } else if (available.length === 1 && available[0].confirmed) {
        setPregnancyId(String(available[0].id))
        setFetusId(String(available[0].fetus_id))
      } else if (new Set(available.map((record) => record.fetus_id)).size === 1) {
        setFetusId(String(available[0].fetus_id))
      }
    }).catch(() => {
      if (active) setStatus('Could not load pregnancy records.')
    })
    return () => { active = false }
  }, [patientId, requestedPregnancyId])

  const availableFetuses = useMemo(() => [...new Set(pregnancies.map((pregnancy) => String(pregnancy.fetus_id)))], [pregnancies])
  const fetusPregnancies = useMemo(
    () => pregnancies.filter((pregnancy) => String(pregnancy.fetus_id) === String(fetusId)),
    [pregnancies, fetusId],
  )

  const refresh = async (selectedId = pregnancyId, requestedExam = selectedExamination) => {
    if (!selectedId) return
    setLoading(true)
    try {
      const [measurementResult, analysisResult, documentResult] = await Promise.all([
        fetalGrowthService.getMeasurements(selectedId),
        fetalGrowthService.getAnalysis(selectedId, requestedExam || undefined),
        fetalGrowthService.getDocuments(selectedId),
      ])
      setMeasurements(measurementResult.data || [])
      setAnalysisData(analysisResult.data || null)
      setDocuments(documentResult.data || [])
      const chosen = analysisResult.data?.analysis?.selected_examination
      if (chosen && chosen !== requestedExam) setSelectedExamination(chosen)
    } catch (error) {
      setStatus(error?.response?.data?.detail || 'Could not load fetal growth analysis.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (pregnancyId) refresh(pregnancyId, selectedExamination || undefined)
  }, [pregnancyId, selectedExamination])

  const handleFetusChange = (nextFetusId) => {
    setFetusId(nextFetusId)
    const matches = pregnancies.filter((pregnancy) => String(pregnancy.fetus_id) === String(nextFetusId))
    if (!matches.some((pregnancy) => String(pregnancy.id) === String(pregnancyId))) {
      setPregnancyId(String(matches[0]?.id || ''))
    }
    setSelectedExamination('')
  }

  const handlePregnancyChange = (nextPregnancyId) => {
    setPregnancyId(nextPregnancyId)
    setSelectionOpen(false)
    setStatus('')
    const pregnancy = pregnancies.find((item) => String(item.id) === String(nextPregnancyId))
    if (pregnancy) setFetusId(String(pregnancy.fetus_id))
    setSelectedExamination('')
    setAnalysisData(null)
    setMeasurements([])
    setDocuments([])
  }

  const upload = async () => {
    if (!files.length) {
      setStatus('Choose PDF documents to analyse.')
      return
    }
    setLoading(true)
    setStatus('')
    try {
      if (!pregnancies.some((record) => String(record.id) === pregnancyId && record.confirmed)) {
        const result = await fetalGrowthService.analyzeDocuments(files)
        const analysed = result.data || []
        const firstValid = analysed.findIndex((item) => !item.error)
        setAnalysisPreview(analysed)
        setPreviewIndex(Math.max(0, firstValid))
        setPreviewExam('')
        setActiveTab('Overview')
        if (!analysed.length) setStatus('No reports were returned for analysis.')
        setFiles([])
        return
      }

      setAnalysisPreview([])
      const scanFromSelection = selectedExamination?.startsWith('scan:') ? selectedExamination.slice('scan:'.length) : undefined
      const scanId = scanFromSelection || searchParams.get('scanId') || undefined
      const result = await fetalGrowthService.uploadDocuments(pregnancyId, files, scanId)
      const errors = result.data?.filter((item) => item.error)
      setStatus(errors?.length
        ? `${errors.length} document(s) need attention: ${errors.map((item) => item.error).join('; ')}`
        : 'Documents processed. Review the extracted evidence and confirm measurements before analysis.')
      setFiles([])
      await refresh(pregnancyId, selectedExamination)
    } catch (error) {
      setStatus(error?.response?.data?.detail || 'Document upload failed.')
    } finally {
      setLoading(false)
    }
  }

  const updateReview = async (row, reviewStatus) => {
    try {
      await fetalGrowthService.updateMeasurement(row.id, {
        numerical_value: row.numerical_value,
        unit: row.unit,
        reported_percentile: row.reported_percentile,
        review_status: reviewStatus,
      })
      await refresh(pregnancyId, selectedExamination)
    } catch (error) {
      setStatus(error?.response?.data?.detail || 'Could not update review status.')
    }
  }

  const examinations = analysisData?.examinations || []
  const previewDocument = analysisPreview[previewIndex]
  const preview = useMemo(
    () => buildFetalReportPreview(previewDocument, previewExam),
    [previewDocument, previewExam],
  )
  const activeData = previewDocument ? preview?.data : analysisData
  const activeMeasurements = previewDocument ? preview?.measurements || [] : measurements
  const activeDocuments = previewDocument ? preview?.data.documents || [] : documents
  const activeExamination = previewDocument ? preview?.selectedExamination : selectedExamination
  const missingNames = activeData?.missing_measurements || []

  return (
    <div className="min-h-0 flex-1 overflow-auto bg-slate-50 p-4 text-sm text-slate-900">
      <div className="mx-auto max-w-[1500px] space-y-4">
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col gap-3 border-b border-slate-200 px-5 py-4 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-teal-700">Fetal growth and development</p>
              <h1 className="mt-1 text-xl font-semibold text-slate-950">Patient #{patientId}</h1>
            </div>
            {loading && <span className="text-xs text-slate-500">Loading records…</span>}
          </div>

          {!previewDocument && <details
            className="border-b border-slate-200 px-4 py-3"
            open={selectionOpen}
            onToggle={(event) => setSelectionOpen(event.currentTarget.open)}
          >
            <summary className="cursor-pointer text-sm font-medium text-slate-700">
              Change analysis selection
            </summary>
            <div className="grid gap-3 pt-3 md:grid-cols-3">
              <label className="field-label">
                <span>Fetus</span>
                <select className="field-control" value={fetusId} onChange={(event) => handleFetusChange(event.target.value)} disabled={!availableFetuses.length}>
                  <option value="">{availableFetuses.length ? 'Select a fetus' : 'No fetus available'}</option>
                  {availableFetuses.map((id) => <option key={id} value={id}>Fetus {id}</option>)}
                </select>
              </label>
              <label className="field-label">
                <span>Pregnancy</span>
                <select className="field-control" value={pregnancyId} onChange={(event) => handlePregnancyChange(event.target.value)} disabled={!fetusPregnancies.length}>
                  <option value="">Select a pregnancy</option>
                  {fetusPregnancies.map((pregnancy) => (
                    <option key={pregnancy.id} value={pregnancy.id}>{pregnancy.label || `Pregnancy #${pregnancy.id}`} {pregnancy.confirmed ? '· confirmed' : '· needs confirmation'}</option>
                  ))}
                </select>
              </label>
              <label className="field-label">
                <span>Examination</span>
                <select className="field-control" value={selectedExamination} onChange={(event) => setSelectedExamination(event.target.value)} disabled={!examinations.length}>
                  {!examinations.length && <option value="">No examination available</option>}
                  {examinations.map((examination) => <option key={examination.id} value={examination.id}>{examinationLabel(examination)}</option>)}
                </select>
              </label>
            </div>
          </details>}

          <div className="flex flex-col gap-3 p-4 md:flex-row md:items-end">
            <label className="field-label flex-1">
              <span>Ultrasound and echocardiography PDF reports</span>
              <input
                type="file"
                accept=".pdf,application/pdf"
                multiple
                disabled={loading}
                className="field-control py-1.5"
                onChange={(event) => {
                  setFiles(Array.from(event.target.files || []))
                }}
              />
            </label>
            <button type="button" className="primary-button" onClick={upload} disabled={loading}>
              <FileUp className="h-4 w-4" /> {loading ? 'Processing…' : 'Analyse Documents'}
            </button>
          </div>
        </section>

        {status && <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">{status}</div>}

        {previewDocument && (
          <section className="flex flex-wrap items-end gap-3 rounded-xl border border-teal-200 bg-white p-4">
            <div className="min-w-0 flex-1">
              <h2 className="break-words font-semibold text-slate-900">{previewDocument.filename}</h2>
              <p className="mt-1 text-xs text-slate-600">Uploaded report preview · Extracted values need review</p>
            </div>
            {analysisPreview.length > 1 && (
              <label className="field-label">
                <span>Report</span>
                <select className="field-control" value={previewIndex} onChange={(event) => {
                  setPreviewIndex(Number(event.target.value))
                  setPreviewExam('')
                }}>
                  {analysisPreview.map((report, index) => (
                    <option key={index} value={index}>{report.filename}{report.error ? ' · needs attention' : ''}</option>
                  ))}
                </select>
              </label>
            )}
            {preview?.data.examinations.length > 1 && (
              <label className="field-label">
                <span>Examination</span>
                <select className="field-control" value={activeExamination} onChange={(event) => setPreviewExam(event.target.value)}>
                  {preview.data.examinations.map((exam) => <option key={exam.id} value={exam.id}>{examinationLabel(exam)}</option>)}
                </select>
              </label>
            )}
            {analysisData && <button type="button" className="secondary-button" onClick={() => setAnalysisPreview([])}>Back to saved records</button>}
          </section>
        )}

        <div role="tablist" aria-label="Fetal analysis sections" className="flex gap-1 overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-1">
          {tabs.map((tab, index) => (
            <button
              type="button"
              role="tab"
              id={`fetal-analysis-tab-${index}`}
              aria-controls="fetal-analysis-panel"
              aria-selected={activeTab === tab}
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`whitespace-nowrap rounded-md px-3 py-2 text-sm font-medium ${activeTab === tab ? 'bg-white text-teal-700 shadow-sm ring-1 ring-slate-200' : 'text-slate-600'}`}
            >
              {tab}
            </button>
          ))}
        </div>

        <div role="tabpanel" id="fetal-analysis-panel" aria-labelledby={`fetal-analysis-tab-${tabs.indexOf(activeTab)}`}>
          {previewDocument?.error ? (
            <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">{previewDocument.error}</p>
          ) : !activeData ? (
            <p className="rounded-xl border border-slate-200 bg-white p-4 text-slate-600">
              {loading ? 'Loading report data…' : 'Choose a PDF and click Analyse Documents to view the results.'}
            </p>
          ) : (
            <>
              {activeTab === 'Overview' && <FetalOverview data={activeData} measurements={activeMeasurements} selectedExamination={activeExamination} />}
              {activeTab === 'Cardiac Analysis' && <FetalCardiacAnalysis measurements={activeMeasurements} findings={activeData.findings} selectedExamination={activeExamination} />}
              {activeTab === 'Medical Findings' && <FetalMedicalSummary data={{ ...activeData, documents: activeDocuments }} measurements={activeMeasurements} selectedExamination={activeExamination} />}
              {activeTab === 'Growth and Biometry' && <FetalGrowthCharts measurements={activeMeasurements} analysisData={activeData} selectedExamination={activeExamination} />}
            </>
          )}
        </div>

        {activeDocuments.length > 0 && (
          <details className="rounded-xl border border-slate-200 bg-white p-4">
            <summary className="cursor-pointer text-sm font-semibold text-slate-900">
              <span className="inline-flex items-center gap-2"><Activity className="h-4 w-4 text-teal-700" /> Source documents and measurement review</span>
              <span className="ml-2 text-xs font-normal text-slate-500">{activeDocuments.length} document(s) · {activeMeasurements.length} extracted measurement(s)</span>
            </summary>

            <div className="mt-4">
              <h2 className="text-sm font-semibold text-slate-900">Uploaded source documents</h2>
              {activeDocuments.length ? (
                <div className="mt-3 overflow-x-auto">
                  <table className="data-table">
                    <thead><tr><th>Filename</th><th>Format</th><th>Pages</th><th>Processing</th><th>Uploaded</th></tr></thead>
                    <tbody>{activeDocuments.map((doc) => (
                      <tr key={doc.id}>
                        <td>{doc.filename}</td><td>{doc.document_format || 'Unknown'}</td><td>{doc.page_count ?? '—'}</td>
                        <td>{doc.processing_status}{doc.error ? ` · ${doc.error}` : ''}</td><td>{doc.created_at || '—'}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              ) : <p className="mt-2 text-sm text-slate-500">No source documents have been uploaded.</p>}
              <p className="mt-2 text-xs text-slate-500">Source text is shown with each finding and measurement below. Original PDF viewing is not available in this interface.</p>
            </div>

            <div className="mt-5">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-900">Extracted measurement evidence</h2>
                {missingNames.length > 0 && <span className="text-xs text-amber-700">{missingNames.length} parameter(s) not documented</span>}
              </div>
              {activeMeasurements.length ? (
                <div className="overflow-x-auto">
                  <table className="data-table">
                    <thead><tr><th>Measurement</th><th>Value</th><th>As reported</th><th>GA</th><th>Date</th><th>Source</th><th>Status</th>{!preview && <th>Review</th>}</tr></thead>
                    <tbody>{activeMeasurements.map((row) => (
                      <tr key={row.id}>
                        <td>{row.measurement_name}</td>
                        <td>{row.numerical_value ?? '—'} {row.unit || ''}</td>
                        <td>{row.original_value != null ? `${row.original_value} ${row.original_unit || ''}` : '—'}</td>
                        <td>{row.gestational_weeks != null ? `${row.gestational_weeks}${row.gestational_days != null ? `+${row.gestational_days}` : ' weeks'}` : '—'}</td>
                        <td>{row.examination_date || '—'}</td>
                        <td className="max-w-64 whitespace-normal">{row.source_filename || `Document #${row.document_id}`} · page {row.source_page ?? 'unknown'}<details className="mt-1"><summary className="cursor-pointer text-xs text-teal-700">Evidence</summary><p className="mt-1 whitespace-pre-wrap text-xs text-slate-600">{row.source_evidence || 'No source text retained'}</p></details></td>
                        <td>{row.review_status}</td>
                        {!preview && <td>
                          <select
                            className="field-control h-8 min-w-28"
                            value={row.review_status}
                            onChange={(event) => updateReview(row, event.target.value)}
                            aria-label={`Review ${row.measurement_name} from ${row.source_filename || 'source document'}`}
                          >
                            <option value="pending">Pending</option>
                            <option value="confirmed">Confirmed</option>
                            <option value="rejected">Rejected</option>
                          </select>
                        </td>}
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              ) : <p className="text-sm text-slate-500">No measurements are available for this report.</p>}
            </div>
          </details>
        )}
      </div>
    </div>
  )
}
