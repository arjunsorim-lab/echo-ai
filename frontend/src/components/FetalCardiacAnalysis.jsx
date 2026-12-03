import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const CARDIAC_SECTIONS = [
  ['Heart rate and rhythm', /^(FHR|heart_rate|rhythm)/i],
  ['Heart position and cardiac axis', /(position|axis)/i],
  ['Chambers and septa', /(atrium|ventricle|sept|chamber|atrial|ventricular)/i],
  ['Heart valves', /(valve|mitral|tricuspid|pulmonary_valve|aortic_valve)/i],
  ['Outflow tracts', /(outflow|aorta|aortic|pulmonary_artery|arterial)/i],
  ['Cardiac dimensions and function', /(cardiac|ventricle|atrium|function|fraction|ratio)/i],
  ['Cardiac Doppler measurements', /(doppler|artery|venosus|velocity|PI|RI|PSV|PIV|ratio)/i],
]

const FINDING_SECTION_PATTERNS = {
  'Heart rate and rhythm': /heart rate|rhythm|fetal heart activity/i,
  'Heart position and cardiac axis': /heart position|position of (?:the )?heart|cardiac axis|heart axis/i,
  'Chambers and septa': /atrium|ventricle|septum|chamber|atrial|ventricular/i,
  'Heart valves': /valve|mitral|tricuspid|pulmonary valve|aortic valve/i,
  'Outflow tracts': /outflow|aorta|aortic|pulmonary artery/i,
  'Cardiac dimensions and function': /cardiac dimension|cardiac function|contractility|fraction|cardiothoracic/i,
  'Cardiac Doppler measurements': /cardiac doppler|ductus venosus|umbilical artery|middle cerebral artery|blood flow|velocity/i,
}

function displayValue(row) {
  if (row?.numerical_value == null) return 'Value unavailable'
  return `${row.numerical_value} ${row.unit || ''}`.trim()
}

function statusLabel(status) {
  if (status === 'confirmed') return 'Confirmed'
  if (status === 'rejected') return 'Rejected'
  return 'Needs review'
}

function MeasurementDetail({ row }) {
  return (
    <details key={`measurement-${row.id}`} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <summary className="cursor-pointer text-sm font-medium text-slate-800">
        {row.measurement_name.replaceAll('_', ' ')}: {displayValue(row)}
        <span className="ml-2 text-xs font-normal text-slate-500">{statusLabel(row.review_status)}</span>
      </summary>
      <div className="mt-2 space-y-1 text-xs leading-5 text-slate-600">
        <p>{row.source_filename || `Document #${row.document_id}`} · {row.examination_date || 'date unavailable'} · page {row.source_page ?? 'unknown'}</p>
        {row.original_value != null && row.original_unit && (
          <p>As printed: {row.original_value} {row.original_unit}</p>
        )}
        {row.source_evidence && <p className="whitespace-pre-wrap">Source text: {row.source_evidence}</p>}
      </div>
    </details>
  )
}

function FindingDetail({ finding }) {
  return (
    <details key={`finding-${finding.id}`} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <summary className="cursor-pointer text-sm font-medium text-slate-800">{finding.finding_text}</summary>
      <div className="mt-2 space-y-1 text-xs leading-5 text-slate-600">
        <p>{finding.source_filename || `Document #${finding.document_id}`} · {finding.examination_date || 'date unavailable'} · page {finding.source_page ?? 'unknown'} · {statusLabel(finding.review_status)}</p>
        {finding.source_evidence && <p className="whitespace-pre-wrap">Source text: {finding.source_evidence}</p>}
      </div>
    </details>
  )
}

export default function FetalCardiacAnalysis({ measurements = [], findings = [], selectedExamination }) {
  const allRows = measurements.filter((row) => row.review_status !== 'rejected')
  const allFindingRows = findings.filter((row) => row.review_status !== 'rejected')
  const rows = allRows.filter((row) => !selectedExamination || row.examination_key === selectedExamination)
  const findingRows = allFindingRows.filter((row) => !selectedExamination || row.examination_key === selectedExamination)
  const cardiacMeasurements = rows.filter((row) => CARDIAC_SECTIONS.some(([, pattern]) => pattern.test(row.measurement_name)))
  const cardiacFindings = findingRows.filter((row) => /(cardiac|heart|rhythm|impression|diagnosis|recommendation|valve|ventric|atrial|sept|outflow|aorta|pulmonary|doppler|axis|position)/i.test(`${row.finding_type} ${row.finding_text}`))

  const trendByExam = new Map()
  allRows.filter((row) => row.measurement_name === 'FHR' && row.unit === 'bpm' && row.review_status === 'confirmed' && row.numerical_value != null && row.examination_key)
    .forEach((row) => {
      const existing = trendByExam.get(row.examination_key)
      if (!existing) trendByExam.set(row.examination_key, { row, values: new Set([Number(row.numerical_value)]) })
      else existing.values.add(Number(row.numerical_value))
    })
  const trend = Array.from(trendByExam.values())
    .filter((item) => item.values.size === 1)
    .map((item) => ({
      week: Number(item.row.gestational_decimal),
      value: Number(item.row.numerical_value),
      date: item.row.examination_date || 'Date unavailable',
      source: `${item.row.source_filename || `Document #${item.row.document_id}`} · page ${item.row.source_page ?? 'unknown'}`,
    }))
    .filter((point) => Number.isFinite(point.week))
    .sort((a, b) => a.week - b.week)
  const hasComparableSerialTrend = trend.length > 1
    && new Set(trend.map((point) => point.week)).size > 1
    && trend.every((point) => point.date !== 'Date unavailable')
    && new Set(trend.map((point) => point.date)).size > 1

  const selectedFhrRows = rows.filter((row) => row.measurement_name === 'FHR' && row.unit === 'bpm' && row.examination_key === selectedExamination)
  const selectedFhrValues = new Set(selectedFhrRows.map((row) => `${row.numerical_value}|${row.unit}`))
  const selectedFhr = selectedFhrValues.size === 1 ? selectedFhrRows[0] : null
  const renderSection = (title, sectionMeasurements, sectionFindings = []) => (
    <section key={title} className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">{title}</h2>
      {sectionMeasurements.length || sectionFindings.length ? (
        <div className="mt-3 space-y-2">
          {sectionMeasurements.map((row) => <MeasurementDetail key={row.id} row={row} />)}
          {sectionFindings.map((finding) => <FindingDetail key={finding.id} finding={finding} />)}
        </div>
      ) : <p className="mt-2 text-sm text-slate-500">No information documented in the available reports.</p>}
    </section>
  )

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-900">Fetal heart rate trend</h2>
        {hasComparableSerialTrend ? (
          <div className="mt-3 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trend} margin={{ top: 10, right: 18, bottom: 12, left: 2 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="week" type="number" domain={[10, 40]} ticks={[10, 15, 20, 25, 30, 35, 40]} unit=" w" />
                <YAxis unit=" bpm" />
                <Tooltip labelFormatter={(week) => `${week} weeks`} formatter={(value) => [`${value} bpm`, 'Recorded rate']} />
                <Line type="linear" dataKey="value" name="Recorded fetal heart rate" stroke="#0f766e" strokeWidth={2} dot={{ r: 4 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        ) : selectedFhrValues.size > 1 ? (
          <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Conflicting heart-rate values are recorded for this examination. Review the source documents before using a value.</p>
        ) : selectedFhr ? (
          <div className="mt-3 rounded-lg bg-slate-50 p-3">
            <p className="text-lg font-semibold text-slate-900">{displayValue(selectedFhr)}</p>
            <p className="mt-1 text-xs text-slate-500">Single recorded value · {selectedFhr.examination_date || 'date unavailable'} · {statusLabel(selectedFhr.review_status)}</p>
            <p className="mt-1 text-xs text-slate-500">Heart rate alone does not establish normal cardiac anatomy.</p>
          </div>
        ) : <p className="mt-3 text-sm text-slate-500">No fetal heart-rate measurement is documented for this examination.</p>}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        {CARDIAC_SECTIONS.map(([title, pattern]) => renderSection(
          title,
          cardiacMeasurements.filter((row) => pattern.test(row.measurement_name)),
          cardiacFindings.filter((finding) => FINDING_SECTION_PATTERNS[title]?.test(finding.finding_text)),
        ))}
        {renderSection(
          'Reported cardiac abnormalities and clinical impression',
          [],
          cardiacFindings,
        )}
      </div>
      <p className="rounded-lg bg-slate-100 p-3 text-xs leading-5 text-slate-600">Only reported information is shown. Missing details do not imply normal anatomy.</p>
    </div>
  )
}
