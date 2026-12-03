import { useMemo, useState } from 'react'
import { growthTimingMessage } from './fetalGrowthTiming'
import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const STANDARD_PARAMETERS = [
  ['EFW', 'Estimated fetal weight'],
  ['HC', 'Head circumference'],
  ['AC', 'Abdominal circumference'],
  ['BPD', 'Biparietal diameter'],
  ['FL', 'Femur length'],
  ['CRL', 'Crown–rump length'],
  ['AFI', 'Amniotic fluid index'],
  ['MVP', 'Maximum vertical pocket'],
  ['OFD', 'Occipitofrontal diameter'],
  ['TCD', 'Transcerebellar diameter'],
  ['umbilical_artery_PI', 'Umbilical artery PI'],
  ['middle_cerebral_artery_PI', 'Middle cerebral artery PI'],
  ['cerebroplacental_ratio', 'Cerebroplacental ratio'],
]
const REQUIRED_UNITS = { EFW: 'g', HC: 'mm', AC: 'mm', BPD: 'mm', FL: 'mm', CRL: 'mm', AFI: 'mm' }

function labelFor(name) {
  const known = STANDARD_PARAMETERS.find(([key]) => key === name)
  return known?.[1] || name.replaceAll('_', ' ').replace(/\bpi\b/gi, 'PI').replace(/\bri\b/gi, 'RI')
}

export default function FetalGrowthCharts({ measurements = [], analysisData, selectedExamination }) {
  const isPreview = analysisData?.isPreview === true
  const selectedRows = measurements.filter((row) => row.examination_key === selectedExamination)
  const availableRows = isPreview ? selectedRows : measurements
  const parameters = useMemo(() => {
    const present = new Set(availableRows.filter((row) => row.review_status !== 'rejected').map((row) => row.measurement_name))
    const known = STANDARD_PARAMETERS.filter(([key]) => present.has(key))
    const otherVascular = [...present]
      .filter((name) => !STANDARD_PARAMETERS.some(([key]) => key === name) && /(artery|doppler|venosus|cerebroplacental|vascular)/i.test(name))
      .sort()
      .map((name) => [name, labelFor(name)])
    return [...known, ...otherVascular]
  }, [availableRows])

  const [parameter, setParameter] = useState('')
  const activeParameter = parameters.some(([key]) => key === parameter) ? parameter : (parameters[0]?.[0] || '')
  const extractedRows = isPreview
    ? selectedRows.filter((row) => row.measurement_name === activeParameter && row.numerical_value != null)
    : []
  const confirmed = measurements.filter((row) => row.review_status === 'confirmed'
    && row.numerical_value != null
    && (!REQUIRED_UNITS[row.measurement_name] || row.unit === REQUIRED_UNITS[row.measurement_name]))

  const observations = useMemo(() => {
    const grouped = new Map()
    const rows = isPreview ? extractedRows : confirmed
    rows.filter((row) => row.measurement_name === activeParameter && row.gestational_decimal >= 10 && row.gestational_decimal <= 40
      && (!REQUIRED_UNITS[row.measurement_name] || row.unit === REQUIRED_UNITS[row.measurement_name]))
      .forEach((row) => {
        const key = row.examination_key || `row:${row.id}`
        if (!grouped.has(key)) grouped.set(key, [])
        grouped.get(key).push(row)
      })
    const points = [...grouped.values()]
      .filter((items) => new Set(items.map((item) => `${item.numerical_value}|${item.unit}`)).size === 1)
      .map((items) => items[0])
      .map((row) => ({
        ga: Number(row.gestational_decimal),
        value: Number(row.numerical_value),
        unit: row.unit || '',
        date: row.examination_date || 'Date unavailable',
        source: `${row.source_filename || `Document #${row.document_id}`} · page ${row.source_page ?? 'unknown'}`,
        review_status: row.review_status,
      }))
      .sort((a, b) => a.ga - b.ga)
    return new Set(points.map((point) => point.unit)).size > 1 ? [] : points
  }, [confirmed, activeParameter, isPreview, extractedRows])

  const comparisons = analysisData?.analysis?.comparison || {}
  const timingIssue = comparisons.EFW?.timing_issue
  const biometricNames = ['EFW', 'HC', 'AC', 'BPD', 'FL', 'CRL']
  const growthChanges = biometricNames.filter((name) => comparisons[name])
  const currentVerified = selectedRows.filter((row) => row.review_status === 'confirmed' && row.numerical_value != null)
  const verifiedEfw = confirmed.filter((row) => row.measurement_name === 'EFW' && row.examination_date && row.gestational_decimal != null)
  const enoughForObservedComparison = new Set(verifiedEfw.map((row) => row.examination_key)).size >= 2
    && new Set(verifiedEfw.map((row) => row.examination_date)).size >= 2
    && new Set(verifiedEfw.map((row) => Number(row.gestational_decimal))).size >= 2

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Growth and biometry</h2>
            <p className="mt-1 text-xs text-slate-500">
              {isPreview ? 'Extracted points are shown for review when the report gives a complete gestational age.' : 'Only confirmed observations with recorded gestational age are plotted. No missing weeks are filled in.'}
            </p>
          </div>
          <label className="field-label min-w-64">
            <span>Measurement</span>
            <select className="field-control" value={activeParameter} onChange={(event) => setParameter(event.target.value)} disabled={!parameters.length}>
              {parameters.length ? parameters.map(([key, label]) => <option key={key} value={key}>{label}</option>) : <option value="">No measurements available</option>}
            </select>
          </label>
        </div>

        {observations.length ? (
          <div className="mt-4 h-80">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 8, right: 18, bottom: 12, left: 4 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis type="number" dataKey="ga" domain={[10, 40]} ticks={[10, 15, 20, 25, 30, 35, 40]} unit=" w" />
                <YAxis type="number" dataKey="value" unit={observations[0].unit ? ` ${observations[0].unit}` : ''} />
                <Tooltip formatter={(value) => [`${value}${observations[0].unit ? ` ${observations[0].unit}` : ''}`, labelFor(activeParameter)]} labelFormatter={(ga) => `${ga} weeks`} />
                <Scatter data={observations} fill={isPreview ? '#b45309' : '#0f766e'} />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="mt-4 rounded-lg bg-slate-50 p-6 text-center text-sm text-slate-500">
            {parameters.length
              ? isPreview ? 'No plot-ready observations for this measurement between 10 and 40 weeks. Check the extracted values below.' : 'No confirmed observations for this measurement between 10 and 40 weeks.'
              : 'No supported measurements are available yet.'}
          </p>
        )}
        {isPreview && extractedRows.length > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead><tr><th>Reported value</th><th>Gestational age</th><th>Source</th><th>Review status</th></tr></thead>
              <tbody>{extractedRows.map((row) => (
                <tr key={row.id}>
                  <td>{row.original_value ?? row.numerical_value} {row.original_unit ?? row.unit}</td>
                  <td>{row.gestational_weeks == null ? 'Age unavailable' : `${row.gestational_weeks}${row.gestational_days != null ? `+${row.gestational_days}` : ''} weeks`}</td>
                  <td>{row.source_filename} · page {row.source_page ?? 'unknown'}</td>
                  <td>Needs review</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {!isPreview && observations.length > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead><tr><th>Gestational age</th><th>Value</th><th>Examination date</th><th>Source</th></tr></thead>
              <tbody>{observations.map((row, index) => (
                <tr key={`${row.date}-${row.ga}-${index}`}>
                  <td>{row.ga.toFixed(1)} weeks</td><td>{row.value} {row.unit}</td><td>{row.date}</td><td>{row.source}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-900">Biometric comparison</h2>
        {growthChanges.length ? (
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead><tr><th>Measurement</th><th>Previous confirmed</th><th>Selected examination</th><th>Observed difference</th></tr></thead>
              <tbody>{growthChanges.map((name) => {
                const item = comparisons[name]
                return <tr key={name}>
                  <td>{labelFor(name)}</td>
                  <td>{item.previous.numerical_value} {item.previous.unit} · {item.previous.examination_date || 'date unavailable'}</td>
                  <td>{item.current.numerical_value} {item.current.unit} · {item.current.examination_date || 'date unavailable'}</td>
                  <td>{item.change > 0 ? '+' : ''}{item.change} {item.current.unit}</td>
                </tr>
              })}</tbody>
            </table>
          </div>
        ) : <p className="mt-2 text-sm text-slate-500">No previous confirmed biometric values are available for comparison with this examination.</p>}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-900">Observed growth summary</h2>
        {comparisons.EFW ? (
          <p className="mt-2 text-sm leading-6 text-slate-700">
            Confirmed estimated fetal weight changed by {comparisons.EFW.change > 0 ? '+' : ''}{comparisons.EFW.change} g between the selected examination and the previous comparable examination.
            {comparisons.EFW.growth_velocity_g_per_week != null
              ? ` The observed change rate was ${comparisons.EFW.growth_velocity_g_per_week} g/week.`
              : ` ${growthTimingMessage(timingIssue) || 'A change rate requires verified dates, gestational ages, and compatible units.'}`}
          </p>
        ) : <p className="mt-2 text-sm text-slate-500">{isPreview
          ? `${selectedRows.filter((row) => parameters.some(([name]) => name === row.measurement_name)).length} growth, biometry, and vascular observations extracted for review. Growth comparisons require verified measurements from distinct examinations.`
          : 'There are not two confirmed estimated fetal weight observations for this selected examination.'}</p>}
      </section>

      <section className="rounded-xl border border-teal-200 bg-teal-50 p-4">
        <h2 className="text-sm font-semibold text-teal-950">Growth outlook</h2>
        <p className="mt-2 text-sm leading-6 text-teal-900">
          {timingIssue ? growthTimingMessage(timingIssue) : enoughForObservedComparison
            ? 'Verified data are available to describe observed measurements and changes. No future growth forecast or clinical risk estimate is produced.'
            : 'There is not enough verified, dated information for an observed growth-rate calculation. A forecast is not produced.'}
        </p>
        <p className="mt-2 text-xs leading-5 text-teal-800">
          {currentVerified.length} confirmed measurement(s) belong to the selected examination. Gestational-age reference curves and clinician-approved predictive models are not configured.
        </p>
      </section>
    </div>
  )
}
