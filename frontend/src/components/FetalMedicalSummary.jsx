const GROUPS = [
  ['Reported clinical concerns', 'concern'],
  ['Reassuring reported observations', 'reassuring'],
  ['Limitations and unassessed parameters', 'limitation'],
  ['Documented clinician recommendations', 'recommendation'],
  ['Other source-reported observations', 'other'],
]

function classify(finding) {
  const text = `${finding.finding_type || ''} ${finding.finding_text || ''}`.toLowerCase()
  if (/recommendation/.test(finding.finding_type || '')) return 'recommendation'
  if (/^(?:diagnosis|indication|impression)$/.test(finding.finding_type || '')
    && /growth restriction|growth retardation|increased umbilical artery/i.test(text)) return 'concern'
  if (/not visuali[sz]ed|not assessed|unable to assess|limited views?|suboptimal|inadequate|not evaluable/.test(text)) return 'limitation'
  if (/\bnormal\b|\bunremarkable\b|\breassuring\b|\bno (?:structural )?abnormalit|\bno anomaly|\bwithout abnormalit|\bno evidence of/.test(text)) return 'reassuring'
  if (/\babnormal\b|\bsuspect|\bsuspicious|\bconcern|\bpatholog|\banomal|\bdefect|\binsufficien|\bregurgitation|\bstenosis/.test(text)) return 'concern'
  return 'other'
}

function Status({ value }) {
  const label = value === 'confirmed' ? 'Confirmed' : value === 'rejected' ? 'Rejected' : 'Needs review'
  const style = value === 'confirmed' ? 'bg-emerald-50 text-emerald-800' : value === 'rejected' ? 'bg-slate-100 text-slate-500' : 'bg-amber-50 text-amber-800'
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${style}`}>{label}</span>
}

function Finding({ item }) {
  return (
    <details key={item.id} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <summary className="cursor-pointer text-sm text-slate-800">{item.finding_text}</summary>
      <div className="mt-2 space-y-2 text-xs leading-5 text-slate-600">
        <p>
          {item.source_filename || `Document #${item.document_id}`} · {item.examination_date || 'date unavailable'} · page {item.source_page ?? 'unknown'} · <Status value={item.review_status} />
        </p>
        {item.source_evidence && <p className="whitespace-pre-wrap rounded bg-slate-50 p-2">Source evidence: {item.source_evidence}</p>}
      </div>
    </details>
  )
}

export default function FetalMedicalSummary({ data, measurements = [], selectedExamination }) {
  const allFindings = (data?.findings || []).filter((item) => item.review_status !== 'rejected')
  const findings = allFindings.filter((item) => !selectedExamination || item.examination_key === selectedExamination)
  const unassignedFindings = allFindings.filter((item) => !item.examination_key)
  const classified = Object.fromEntries(GROUPS.map(([, key]) => [key, findings.filter((item) => classify(item) === key)]))
  const selectedMeasurements = measurements.filter((row) => row.examination_key === selectedExamination)
  const verification = selectedMeasurements.filter((row) => row.review_status === 'pending')
  const errors = (data?.documents || []).filter((doc) => doc.processing_status === 'error' || doc.error)

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        {GROUPS.map(([title, key]) => (
          <section key={key} className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
            {classified[key]?.length ? (
              <div className="mt-3 space-y-2">
                {classified[key].map((item) => <Finding key={item.id} item={item} />)}
              </div>
            ) : <p className="mt-2 text-sm text-slate-500">No items in this category were extracted from the selected examination.</p>}
          </section>
        ))}
      </div>

      {selectedExamination && unassignedFindings.length > 0 && (
        <section className="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <h2 className="text-sm font-semibold text-amber-950">Findings without an examination date</h2>
          <p className="mt-1 text-xs text-amber-900">These findings are not assigned to the selected examination because the source date is missing.</p>
          <div className="mt-3 space-y-2">{unassignedFindings.map((item) => <Finding key={item.id} item={item} />)}</div>
        </section>
      )}

      <section className="rounded-xl border border-amber-200 bg-amber-50 p-4">
        <h2 className="text-sm font-semibold text-amber-900">Pending measurement verification</h2>
        {verification.length ? (
          <ul className="mt-2 space-y-2 text-sm text-amber-900">
            {verification.map((row) => (
              <li key={row.id}>
                {row.measurement_name}: {row.numerical_value ?? 'value unavailable'} {row.unit || ''} · {row.source_filename || `Document #${row.document_id}`} · {row.examination_date || 'date unavailable'} · page {row.source_page ?? 'unknown'}
              </li>
            ))}
          </ul>
        ) : <p className="mt-2 text-sm text-amber-900">No pending extracted measurements for this examination.</p>}
        <p className="mt-2 text-xs text-amber-800">Review extracted values against the source report before using them in calculations.</p>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-900">Extraction errors</h2>
        {errors.length ? (
          <ul className="mt-2 space-y-2 text-sm text-rose-800">
            {errors.map((doc) => <li key={doc.id}>{doc.filename}: {doc.error || 'Document processing failed'}</li>)}
          </ul>
        ) : <p className="mt-2 text-sm text-slate-500">No processing errors are recorded for stored documents.</p>}
      </section>
      <p className="rounded-lg bg-slate-100 p-3 text-xs leading-5 text-slate-600">
        Report wording is reproduced for review. Category labels use explicit wording only; they do not replace clinician interpretation.
      </p>
    </div>
  )
}
