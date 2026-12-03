import { growthTimingMessage } from './fetalGrowthTiming'

function formatNumber(value, maximumFractionDigits = 1) {
  if (value == null || !Number.isFinite(Number(value))) return null
  return Number(value).toLocaleString(undefined, { maximumFractionDigits })
}

function reviewLabel(row) {
  if (!row) return null
  if (row.review_status === 'confirmed') return 'Confirmed'
  if (row.review_status === 'rejected') return 'Rejected'
  return 'Needs review'
}

function sourceLabel(row) {
  const name = row?.source_filename || (row?.document_id ? `Document #${row.document_id}` : 'Source unavailable')
  return `${name}${row?.source_page ? ` · page ${row.source_page}` : ''}`
}

const REQUIRED_UNITS = { EFW: 'g', FHR: 'bpm', HC: 'mm', AC: 'mm', BPD: 'mm', FL: 'mm', CRL: 'mm' }

export default function FetalOverview({ data, measurements = [], selectedExamination }) {
  const analysis = data?.analysis || {}
  const latest = analysis.latest || {}
  const examination = data?.examinations?.find((item) => item.id === selectedExamination)
  const selectedMeasurements = measurements.filter((row) => row.examination_key === selectedExamination)
  const gestations = selectedMeasurements.filter((row) => row.review_status !== 'rejected' && row.gestational_weeks != null)
  const gestationValues = new Set(gestations.map((row) => `${row.gestational_weeks}|${row.gestational_days ?? ''}`))
  const gestationRow = gestationValues.size === 1 ? gestations[0] : null
  const dating = selectedMeasurements.find((row) => Object.keys(row.gestational_ages || {}).length)?.gestational_ages
  const unresolved = selectedMeasurements.filter((row) => row.review_status === 'pending')
  const missingGestation = selectedMeasurements.filter((row) => row.review_status !== 'rejected' && row.numerical_value != null && row.gestational_decimal == null)
  const invalidUnits = selectedMeasurements.filter((row) => row.review_status !== 'rejected' && REQUIRED_UNITS[row.measurement_name] && row.unit !== REQUIRED_UNITS[row.measurement_name])
  const conflicting = selectedMeasurements.reduce((items, row) => {
    const key = row.measurement_name
    const value = `${row.numerical_value} ${row.unit}`
    if (!items[key]) items[key] = new Set()
    if (row.review_status !== 'rejected' && row.numerical_value != null) items[key].add(value)
    return items
  }, {})
  const conflictNames = Object.entries(conflicting).filter(([, values]) => values.size > 1).map(([name]) => name)

  const cards = [
    {
      title: 'Gestational age',
      value: gestationRow?.gestational_weeks != null
        ? `${gestationRow.gestational_weeks}${gestationRow.gestational_days != null ? `+${gestationRow.gestational_days}` : ''} weeks`
        : gestationValues.size > 1 ? 'Conflicting values' : 'Not documented',
      row: gestationRow,
    },
    {
      title: 'Estimated fetal weight',
      value: latest.EFW?.numerical_value != null
        ? `${formatNumber(latest.EFW.numerical_value, 0)} ${latest.EFW.unit || ''}`.trim()
        : 'Not documented',
      row: latest.EFW,
    },
    {
      title: 'Reported weight percentile',
      value: latest.EFW?.reported_percentile != null
        ? `${formatNumber(latest.EFW.reported_percentile)}th`
        : 'Not reported',
      row: latest.EFW,
    },
    {
      title: 'Fetal heart rate',
      value: latest.FHR?.numerical_value != null && latest.FHR.unit === 'bpm'
        ? `${formatNumber(latest.FHR.numerical_value, 0)} bpm`
        : 'Not documented',
      row: latest.FHR,
    },
  ]

  const comparison = analysis.comparison || {}
  const comparisonRows = ['EFW', 'HC', 'AC', 'BPD', 'FL', 'CRL']
    .filter((name) => comparison[name])
    .map((name) => {
      const item = comparison[name]
      const label = { EFW: 'Estimated fetal weight', HC: 'Head circumference', AC: 'Abdominal circumference', BPD: 'Biparietal diameter', FL: 'Femur length', CRL: 'Crown–rump length' }[name]
      return { label, item }
    })

  const examFindings = (data?.findings || []).filter((item) => item.examination_key === selectedExamination && item.review_status !== 'rejected')
  const shortSummary = comparison.EFW
    ? `Confirmed estimated fetal weight changed by ${formatNumber(comparison.EFW.change, 0)} g since the previous comparable examination. This is an observed difference; no future growth estimate is shown.`
    : latest.EFW
      ? `An estimated fetal weight is documented for this examination. Its review status is ${reviewLabel(latest.EFW)?.toLowerCase() || 'unknown'}; growth change needs two confirmed comparable examinations.`
      : 'There is no estimated fetal weight documented for this examination. No growth conclusion can be drawn from the available measurements.'

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map(({ title, value, row }) => (
          <section key={title} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</p>
            <p className="mt-2 text-xl font-semibold text-slate-950">{value}</p>
            {row && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                <span>{reviewLabel(row)}</span>
                <span aria-hidden="true">·</span>
                <span>{sourceLabel(row)}</span>
              </div>
            )}
            {title === 'Gestational age' && dating && (
              <div className="mt-2 space-y-1 text-xs text-slate-600">
                {Object.entries(dating).map(([basis, item]) => (
                  <p key={basis} title={item.source_evidence}>
                    {{ by_dates: 'By dates', ultrasound: 'By ultrasound', assigned: 'Assigned dating', reported: 'Reported' }[basis]} · {item.conflicting ? 'Conflicting entries' : `${item.weeks}${item.days != null ? `+${item.days}` : ''} weeks`} · page {item.source_page}
                  </p>
                ))}
              </div>
            )}
          </section>
        ))}
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-900">Examination summary</h2>
        <p className="mt-2 text-sm leading-6 text-slate-700">{shortSummary}</p>
        <p className="mt-2 text-xs text-slate-500">
          {examination?.examination_date || 'Examination date unavailable'}
          {examination?.gestational_weeks != null ? ` · ${examination.gestational_weeks}${examination.gestational_days != null ? `+${examination.gestational_days}` : ''} weeks` : ''}
        </p>
      </section>

      <div className="grid gap-4 xl:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-900">Comparison with previous comparable examination</h2>
          {comparisonRows.length ? (
            <div className="mt-3 overflow-x-auto">
              <table className="data-table">
                <thead><tr><th>Measurement</th><th>Previous</th><th>Selected</th><th>Observed change</th></tr></thead>
                <tbody>{comparisonRows.map(({ label, item }) => (
                  <tr key={label}>
                    <td>{label}</td>
                    <td>{formatNumber(item.previous?.numerical_value)} {item.previous?.unit} · {item.previous?.examination_date || 'date unavailable'}<span className="block text-xs text-slate-500">{sourceLabel(item.previous)}</span></td>
                    <td>{formatNumber(item.current?.numerical_value)} {item.current?.unit} · {item.current?.examination_date || 'date unavailable'}<span className="block text-xs text-slate-500">{sourceLabel(item.current)}</span></td>
                    <td>{item.change > 0 ? '+' : ''}{formatNumber(item.change)} {item.current?.unit}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : <p className="mt-3 text-sm text-slate-500">No previous confirmed, comparable measurements are available.</p>}
          {comparison.EFW?.growth_velocity_g_per_week != null && (
            <p className="mt-3 text-sm text-slate-700">Observed EFW change rate: {formatNumber(comparison.EFW.growth_velocity_g_per_week)} g/week, calculated from confirmed measurements with documented dates and gestational ages.</p>
          )}
          {comparison.EFW?.timing_issue && (
            <p className="mt-3 text-sm text-amber-800">{growthTimingMessage(comparison.EFW.timing_issue)}</p>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-900">Important source-reported findings</h2>
          {examFindings.length ? (
            <ul className="mt-3 space-y-3">
              {examFindings.slice(0, 5).map((finding) => (
                <li key={finding.id} className="border-l-2 border-teal-600 pl-3">
                  <p className="text-sm text-slate-700">{finding.finding_text}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    {finding.source_filename || `Document #${finding.document_id}`} · {finding.examination_date || 'date unavailable'} · page {finding.source_page ?? 'unknown'} · {reviewLabel(finding)}
                  </p>
                </li>
              ))}
            </ul>
          ) : <p className="mt-3 text-sm text-slate-500">No clinical findings are recorded for this examination.</p>}
        </section>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <h2 className="text-sm font-semibold text-amber-900">Measurement verification</h2>
          {unresolved.length || conflictNames.length || missingGestation.length || invalidUnits.length ? (
            <ul className="mt-2 list-inside list-disc space-y-1 text-sm text-amber-900">
              {unresolved.length > 0 && <li>{unresolved.length} extracted measurement(s) still need review.</li>}
              {conflictNames.map((name) => <li key={name}>{name} has conflicting values in this examination.</li>)}
              {missingGestation.length > 0 && <li>{missingGestation.length} value(s) have no complete gestational age and cannot be placed on the 10–40 week chart.</li>}
              {invalidUnits.length > 0 && <li>{invalidUnits.length} value(s) have a missing or unsupported unit and are excluded from verified calculations.</li>}
            </ul>
          ) : <p className="mt-2 text-sm text-amber-900">No pending verification issues for this examination.</p>}
          <p className="mt-2 text-xs text-amber-800">Review the source evidence before confirming extracted values.</p>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="text-sm font-semibold text-slate-900">Available records</h2>
          <p className="mt-2 text-sm text-slate-700">
            {data?.examination_count ?? 0} examination(s) · {data?.document_count ?? 0} document(s)
          </p>
          <p className="mt-1 text-xs text-slate-500">{data?.isPreview ? 'Counts include dated examinations in this PDF.' : 'Counts are limited to the selected pregnancy and fetus.'}</p>
        </section>
      </div>
      <p className="rounded-lg bg-slate-100 p-3 text-xs leading-5 text-slate-600">{data?.disclaimer}</p>
    </div>
  )
}
