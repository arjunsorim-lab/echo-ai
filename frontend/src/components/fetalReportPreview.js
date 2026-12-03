export function buildFetalReportPreview(report, requestedExam) {
  if (!report || report.error) return null

  const addSource = (row, index) => ({
    ...row,
    id: index,
    source_filename: report.filename,
    review_status: 'pending',
    examination_key: row.examination_date
      ? `date:${row.examination_date}`
      : `undated-page:${row.source_page ?? 'unknown'}`,
  })
  const measurements = (report.measurements || []).map(addSource)
  const findings = (report.findings || []).map(addSource)
  const byExam = new Map()
  for (const row of [...measurements, ...findings]) {
    if (!byExam.has(row.examination_key)) {
      byExam.set(row.examination_key, {
        id: row.examination_key,
        examination_date: row.examination_date,
        documents: [row.examination_date ? report.filename : `Page ${row.source_page ?? 'unknown'}`],
      })
    }
  }
  const examinations = [...byExam.values()].sort((a, b) =>
    (b.examination_date || '').localeCompare(a.examination_date || ''),
  )
  const selectedExamination = byExam.has(requestedExam)
    ? requestedExam
    : examinations[0]?.id
  const selectedRows = measurements.filter((row) => row.examination_key === selectedExamination)
  const latest = {}
  for (const name of ['EFW', 'FHR']) {
    const rows = selectedRows.filter((row) => row.measurement_name === name && row.numerical_value != null)
    const values = new Set(rows.map((row) => `${row.numerical_value}|${row.unit}`))
    if (values.size !== 1) continue
    const percentiles = new Set(rows.map((row) => row.reported_percentile).filter((value) => value != null))
    latest[name] = { ...rows[0], reported_percentile: percentiles.size === 1 ? [...percentiles][0] : null }
  }

  return {
    measurements,
    selectedExamination,
    data: {
      isPreview: true,
      analysis: { latest },
      findings,
      examinations,
      examination_count: examinations.filter((exam) => exam.examination_date).length,
      document_count: 1,
      documents: [{ ...report, id: 'preview', processing_status: 'Needs review' }],
      disclaimer: 'These extracted values are temporary and need review against the source report.',
    },
  }
}
