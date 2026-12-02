import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

const CHARTS = [
  ['EFW', 'Estimated fetal weight', 'g'],
  ['FHR', 'Fetal heart rate', 'bpm'],
  ['HC', 'Head circumference', 'mm'],
  ['AC', 'Abdominal circumference', 'mm'],
  ['BPD', 'Biparietal diameter', 'mm'],
  ['FL', 'Femur length', 'mm'],
  ['CRL', 'Crown rump length', 'mm'],
  ['AFI', 'Amniotic fluid index', 'mm'],
  ['umbilical_artery_PI', 'Umbilical artery PI', ''],
  ['umbilical_artery_RI', 'Umbilical artery RI', ''],
  ['middle_cerebral_artery_PI', 'Middle cerebral artery PI', ''],
  ['middle_cerebral_artery_PSV', 'Middle cerebral artery PSV', 'cm/s'],
  ['ductus_venosus_PIV', 'Ductus venosus PIV', ''],
  ['uterine_artery_PI_left', 'Uterine artery PI, left', ''],
  ['uterine_artery_PI_right', 'Uterine artery PI, right', ''],
  ['uterine_artery_PI_mean', 'Uterine artery PI, mean', ''],
  ['uterine_artery_RI_left', 'Uterine artery RI, left', ''],
  ['uterine_artery_RI_right', 'Uterine artery RI, right', ''],
  ['cerebroplacental_ratio', 'Cerebroplacental ratio', ''],
]

export default function FetalGrowthCharts({ measurements = [] }) {
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      {CHARTS.map(([name, title, unit]) => {
        const points = measurements
          .filter((row) => row.measurement_name === name && row.numerical_value != null)
          .filter((row) => row.review_status === 'confirmed')
          .filter((row) => row.gestational_decimal != null)
          .map((row) => ({
            ga: Number(row.gestational_decimal),
            value: Number(row.numerical_value),
            date: row.examination_date || 'Date unavailable',
            page: row.source_page,
          }))
          .sort((a, b) => a.ga - b.ga)

        if (!points.length) {
          return (
            <section key={name} className="rounded-xl border border-slate-200 bg-white p-4">
              <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
              <p className="mt-8 text-center text-sm text-slate-400">No documented measurements</p>
            </section>
          )
        }

        const Chart = points.length === 1 ? ScatterChart : LineChart
        return (
          <section key={name} className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="mb-3 text-sm font-semibold text-slate-900">{title}{unit ? ` (${unit})` : ''}</h3>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                {points.length === 1 ? (
                  <ScatterChart margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis type="number" dataKey="ga" domain={[10, 40]} ticks={[10,20,24,28,32,36,40]} unit=" w" />
                    <YAxis type="number" dataKey="value" name={unit || 'value'} />
                    <Tooltip formatter={(value) => [`${value}${unit ? ` ${unit}` : ''}`, title]} />
                    <Scatter data={points} fill="#0f766e" />
                  </ScatterChart>
                ) : (
                  <LineChart data={points} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="ga" type="number" domain={[10, 40]} ticks={[10,20,24,28,32,36,40]} unit=" w" />
                    <YAxis unit={unit ? ` ${unit}` : ''} />
                    <Tooltip labelFormatter={(ga) => `${ga} weeks`} />
                    <Legend />
                    <Line type="linear" dataKey="value" name={title} stroke="#0f766e" strokeWidth={2} dot={{ r: 4 }} />
                  </LineChart>
                )}
              </ResponsiveContainer>
            </div>
          </section>
        )
      })}
    </div>
  )
}
