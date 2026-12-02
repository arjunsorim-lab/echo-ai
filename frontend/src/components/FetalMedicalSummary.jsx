export default function FetalMedicalSummary({ data, analysis }) {
  const latest = analysis?.latest || {}
  const gestation = latest.EFW || Object.values(latest).find((row) => row?.gestational_weeks != null)
  const formatLatest = (name, suffix = '') => {
    const row = latest[name]
    if (row?.numerical_value == null) return 'No data'
    return `${row.numerical_value}${suffix} · ${row.examination_date || 'Date unavailable'}`
  }

  const cards = [
    ['Gestational age', gestation ? `${gestation.gestational_weeks}+${gestation.gestational_days} weeks` : 'No data', gestation?.examination_date],
    ['Estimated fetal weight', latest.EFW ? `${latest.EFW.numerical_value} ${latest.EFW.unit}` : 'No data', latest.EFW?.examination_date],
    ['Weight percentile', latest.EFW?.reported_percentile != null ? `${latest.EFW.reported_percentile}th` : 'No data', latest.EFW?.examination_date],
    ['Fetal heart rate', latest.FHR ? `${latest.FHR.numerical_value} bpm` : 'No data', latest.FHR?.examination_date],
    ['Growth velocity', analysis?.growth_velocity_g_per_week != null ? `${analysis.growth_velocity_g_per_week} g/week` : 'No data', null],
    ['Amniotic fluid', latest.AFI ? `${latest.AFI.numerical_value} ${latest.AFI.unit}` : 'No data', latest.AFI?.examination_date],
  ]

  return (
    <div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
        {cards.map(([label, value, date]) => (
          <section key={label} className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
            <p className="mt-2 text-lg font-semibold text-slate-950">{value}</p>
            {date && <p className="mt-1 text-xs text-slate-500">{date}</p>}
          </section>
        ))}
      </div>

      <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="text-sm font-semibold text-slate-900">Evidence-grounded descriptions</h3>
        {data?.descriptions?.length ? (
          <div className="mt-3 space-y-3">
            {data.descriptions.map((item, index) => (
              <div key={`${item.section}-${index}`} className="border-l-2 border-teal-500 pl-3">
                <p className="text-sm text-slate-700">{item.text}</p>
                {item.sources?.length > 0 ? (
                  <p className="mt-1 text-xs text-slate-500">
                    Source: {item.sources.map((source) => `${source.filename || `Document #${source.document_id}`} · page ${source.page ?? '?'}`).join(', ')}
                  </p>
                ) : item.source_pages?.length > 0 && (
                  <p className="mt-1 text-xs text-slate-500">Source page(s): {item.source_pages.join(', ')}</p>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-3 text-sm text-slate-500">No extracted findings available.</p>
        )}
        {data?.missing_measurements?.length > 0 && (
          <p className="mt-4 text-xs text-amber-700">
            Missing documented measurements: {data.missing_measurements.join(', ')}
          </p>
        )}
        {data?.missing_weeks?.length > 0 && (
          <p className="mt-2 text-xs text-amber-700">
            No confirmed measurements were documented at weeks: {data.missing_weeks.join(', ')}
          </p>
        )}
        <p className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">{data?.disclaimer}</p>
      </section>
    </div>
  )
}
