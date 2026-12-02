import { useEffect, useMemo, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { Activity, FileUp } from 'lucide-react'
import { fetalGrowthService } from '../api/fetalGrowthService'
import FetalGrowthCharts from '../components/FetalGrowthCharts'
import FetalMedicalSummary from '../components/FetalMedicalSummary'

const tabs = [
  'Overview',
  'Growth and Biometry',
  'Cardiac Analysis',
  'Doppler Analysis',
  'Fetal Wellbeing',
  'Medical Findings',
  'Source Documents',
]

export default function FetalGrowthAnalysis() {
  const { patientId } = useParams()
  const [searchParams] = useSearchParams()
  const [pregnancyId, setPregnancyId] = useState(searchParams.get('pregnancyId') || '')
  const [activeTab, setActiveTab] = useState('Overview')
  const [files, setFiles] = useState([])
  const [measurements, setMeasurements] = useState([])
  const [documents, setDocuments] = useState([])
  const [analysisData, setAnalysisData] = useState(null)
  const [status, setStatus] = useState('')
  const [loading, setLoading] = useState(false)

  const loadPregnancies = async () => {
    const result = await fetalGrowthService.getPregnancies(patientId)
    const availablePregnancies = result.data || []
    const requestedPregnancy = availablePregnancies.find(
      (pregnancy) => String(pregnancy.id) === String(pregnancyId),
    )
    if (pregnancyId && !requestedPregnancy) {
      setPregnancyId('')
      setStatus('The selected pregnancy was not found for this patient.')
    } else if (!pregnancyId && availablePregnancies.length === 1) {
      setPregnancyId(String(availablePregnancies[0].id))
      setStatus('')
    } else if (!pregnancyId && availablePregnancies.length === 0) {
      setStatus('No pregnancy record is available for this patient.')
    } else if (!pregnancyId && availablePregnancies.length > 1) {
      setStatus('Multiple pregnancy records exist. Open analysis with the intended pregnancy ID.')
    }
  }

  const refresh = async (selectedId = pregnancyId) => {
    if (!selectedId) return
    setLoading(true)
    try {
      const [measurementResult, analysisResult, documentResult] = await Promise.all([
        fetalGrowthService.getMeasurements(selectedId),
        fetalGrowthService.getAnalysis(selectedId),
        fetalGrowthService.getDocuments(selectedId),
      ])
      setMeasurements(measurementResult.data || [])
      setAnalysisData(analysisResult.data || null)
      setDocuments(documentResult.data || [])
    } catch (error) {
      setStatus(error?.response?.data?.detail || 'Could not load fetal growth analysis.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadPregnancies().catch(() => setStatus('Could not load pregnancies.'))
  }, [patientId])

  useEffect(() => {
    refresh(pregnancyId)
  }, [pregnancyId])

  const upload = async () => {
    if (!pregnancyId) {
      setStatus('A pregnancy record is required before documents can be linked.')
      return
    }
    if (!files.length) {
      setStatus('Choose PDF documents to analyse.')
      return
    }
    setLoading(true)
    setStatus('')
    try {
      const result = await fetalGrowthService.uploadDocuments(
        pregnancyId,
        files,
        searchParams.get('scanId') || undefined,
      )
      const errors = result.data?.filter((item) => item.error)
      setStatus(errors?.length
        ? `${errors.length} document(s) require attention: ${errors.map((item) => item.error).join('; ')}`
        : 'Documents processed. Review extracted measurements before use.')
      setFiles([])
      await refresh(pregnancyId)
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
      await refresh(pregnancyId)
    } catch (error) {
      setStatus(error?.response?.data?.detail || 'Could not update review status.')
    }
  }

  const missingNames = useMemo(() => analysisData?.missing_measurements || [], [analysisData])

  return (
    <div className="min-h-0 flex-1 overflow-auto bg-slate-50 p-4 text-sm text-slate-900">
      <div className="mx-auto max-w-[1500px] space-y-4">
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col gap-3 border-b border-slate-200 px-5 py-4 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-teal-700">Fetal growth and development</p>
              <h1 className="mt-1 text-xl font-semibold text-slate-950">Patient #{patientId}</h1>
            </div>
          </div>

          <div className="flex flex-col gap-3 p-4 md:flex-row md:items-end">
            <label className="field-label flex-1">
              <span>Medical PDF documents</span>
              <input
                type="file"
                accept=".pdf,application/pdf"
                multiple
                className="field-control py-1.5"
                onChange={(event) => setFiles(Array.from(event.target.files || []))}
              />
            </label>
            <button type="button" className="primary-button" onClick={upload} disabled={loading || !pregnancyId}>
              <FileUp className="h-4 w-4" /> {loading ? 'Processing...' : 'Analyse Documents'}
            </button>
          </div>
        </section>

        {status && <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">{status}</div>}

        <div className="flex gap-1 overflow-x-auto rounded-lg border border-slate-200 bg-slate-50 p-1">
          {tabs.map((tab) => (
            <button
              type="button"
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`whitespace-nowrap rounded-md px-3 py-2 text-sm font-medium ${activeTab === tab ? 'bg-white text-teal-700 shadow-sm ring-1 ring-slate-200' : 'text-slate-600'}`}
            >
              {tab}
            </button>
          ))}
        </div>

        {activeTab === 'Overview' && <FetalMedicalSummary data={analysisData} analysis={analysisData?.analysis} />}
        {activeTab === 'Growth and Biometry' && <FetalGrowthCharts measurements={measurements} />}
        {activeTab === 'Cardiac Analysis' && <FetalGrowthCharts measurements={measurements.filter((row) => /heart|cardiac|ventric|atrial|aortic|pulmonary|^FHR$/i.test(row.measurement_name))} />}
        {activeTab === 'Doppler Analysis' && <FetalGrowthCharts measurements={measurements.filter((row) => /artery|venosus|cerebro|doppler/i.test(row.measurement_name))} />}
        {activeTab === 'Fetal Wellbeing' && <FetalGrowthCharts measurements={measurements.filter((row) => /AFI|MVP|FHR/i.test(row.measurement_name))} />}

        {(activeTab === 'Medical Findings') && (
          <FetalMedicalSummary data={analysisData} analysis={analysisData?.analysis} />
        )}

        {activeTab === 'Source Documents' && (
          <section className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-slate-900">Processed source documents</h2>
            {documents.length ? (
              <div className="mt-3 overflow-x-auto">
                <table className="data-table">
                  <thead><tr><th>Filename</th><th>Format</th><th>Pages</th><th>Status</th><th>Uploaded</th></tr></thead>
                  <tbody>{documents.map((doc) => (
                    <tr key={doc.id}>
                      <td>{doc.filename}</td><td>{doc.document_format}</td><td>{doc.page_count ?? '-'}</td>
                      <td>{doc.processing_status}</td><td>{doc.created_at}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <p className="mt-3 text-sm text-slate-500">No source documents uploaded.</p>}
          </section>
        )}

        {pregnancyId && (
          <section className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900"><Activity className="h-4 w-4 text-teal-700" /> Measurement review</h2>
              {missingNames.length > 0 && <span className="text-xs text-amber-700">{missingNames.length} missing measurements</span>}
            </div>
            {measurements.length ? (
              <div className="overflow-x-auto">
                <table className="data-table">
                  <thead><tr><th>Measurement</th><th>Value</th><th>GA</th><th>Date</th><th>Source document</th><th>Page</th><th>Status</th><th>Evidence</th><th>Action</th></tr></thead>
                  <tbody>{measurements.map((row) => (
                    <tr key={row.id}>
                      <td>{row.measurement_name}</td>
                      <td>{row.numerical_value} {row.unit}</td>
                      <td>{row.gestational_weeks != null ? `${row.gestational_weeks}+${row.gestational_days}` : '-'}</td>
                      <td>{row.examination_date || '-'}</td>
                      <td>{row.source_filename || (row.document_id ? `Document #${row.document_id}` : '-')}</td>
                      <td>{row.source_page}</td>
                      <td>{row.review_status}</td>
                      <td className="max-w-72 whitespace-normal">{row.source_evidence}</td>
                      <td>
                        <select
                          className="field-control h-8 min-w-28"
                          value={row.review_status}
                          onChange={(event) => updateReview(row, event.target.value)}
                        >
                          <option value="pending">Pending</option>
                          <option value="confirmed">Confirmed</option>
                          <option value="rejected">Rejected</option>
                        </select>
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <p className="text-sm text-slate-500">No measurements available for this pregnancy.</p>}
          </section>
        )}
      </div>
    </div>
  )
}
