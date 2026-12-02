const palette = ['#0f766e', '#4584c5', '#e57373', '#64748b']

export function SourceReportedAxisChart({ measurement }) {
  const value = measurement?.value
  if (!Number.isFinite(value) || value < 0 || value > 180) return null

  const hasReference = Number.isFinite(measurement.reference_min)
    && Number.isFinite(measurement.reference_max)
    && measurement.reference_min >= 0
    && measurement.reference_min < measurement.reference_max
    && measurement.reference_max <= 180
  const topValue = Math.max(value, hasReference ? measurement.reference_max : 0)
  const axisMax = Math.max(10, Math.ceil(topValue * 1.15 / 10) * 10)
  const plotTop = 44, plotBottom = 260, plotLeft = 62, plotRight = 418
  const y = (degrees) => plotBottom - (degrees / axisMax) * (plotBottom - plotTop)
  const tickStep = axisMax <= 80 ? 10 : axisMax <= 120 ? 20 : 30
  const ticks = Math.floor(axisMax / tickStep)

  return <div className="mt-4 max-w-3xl rounded-lg border border-slate-200 bg-white p-4">
    <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
      <h4 className="text-sm font-semibold text-slate-900">Source-reported fetal cardiac axis</h4>
      <span className="rounded-full bg-amber-50 px-2 py-1 text-xs text-amber-800">OCR · unverified</span>
    </div>
    <p className="mb-3 text-xs text-slate-600">1 source observation · printed-image transcription · not independently measured</p>
    <div className="overflow-x-auto">
      <svg viewBox="0 0 460 320" role="img" aria-label={`Source-reported cardiac axis ${value} degrees, unverified OCR`} className="block h-auto w-full min-w-[360px] max-w-2xl">
        {Array.from({ length: ticks + 1 }, (_, index) => {
          const degrees = tickStep * index
          return <g key={index}>
            <line x1={plotLeft} x2={plotRight} y1={y(degrees)} y2={y(degrees)} stroke="#e2e8f0" />
            <text x={plotLeft - 9} y={y(degrees) + 4} textAnchor="end" fontSize="11" fill="#475569">{Number(degrees.toFixed(0))}</text>
          </g>
        })}
        {hasReference && <>
          <rect x={plotLeft} y={y(measurement.reference_max)} width={plotRight - plotLeft} height={y(measurement.reference_min) - y(measurement.reference_max)} fill="#0f766e" opacity="0.10" />
          {[measurement.reference_min, measurement.reference_max].map((limit) => <g key={limit}>
            <line x1={plotLeft} x2={plotRight} y1={y(limit)} y2={y(limit)} stroke="#64748b" strokeDasharray="5 4" />
            <text x={plotRight - 4} y={y(limit) - 5} textAnchor="end" fontSize="11" fill="#475569">Printed {limit}°</text>
          </g>)}
        </>}
        <line x1={plotLeft} x2={plotLeft} y1={plotTop} y2={plotBottom} stroke="#475569" />
        <line x1={plotLeft} x2={plotRight} y1={plotBottom} y2={plotBottom} stroke="#475569" />
        <rect x="185" y={y(value)} width="110" height={plotBottom - y(value)} rx="3" fill="#0f766e" />
        <text x="240" y={y(value) - 9} textAnchor="middle" fontSize="16" fontWeight="700" fill="#115e59">{value}°</text>
        <text x="240" y="282" textAnchor="middle" fontSize="12" fill="#334155">Cardiac axis</text>
        <text x="16" y="152" transform="rotate(-90 16 152)" textAnchor="middle" fontSize="12" fill="#334155">Angle (degrees)</text>
      </svg>
    </div>
    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
      {hasReference && <span><span className="mr-1 inline-block h-2 w-3 bg-teal-700 opacity-20" />Printed source interval: {measurement.reference_min}°–{measurement.reference_max}°</span>}
      <span>Sample count: 1 · standard deviation unavailable</span>
    </div>
    <p className="mt-2 text-xs text-amber-800">The range is transcribed from the image and is not an approved reference protocol. Clinician verification is required.</p>
  </div>
}

// Clinical comparison charts only accept reviewed, calibrated observations.
export default function ScientificBarChart({ title, records, unit, sourceImage, sourcePanel }) {
  // Only show calibrated physical measures or supported same-frame ratios.
  // Pixel counts remain internal diagnostics and never become graph bars.
  const values = records.filter((row) => row.decision?.state !== 'rejected' && !row.quality_flags?.length && (row.calibration || (unit === 'ratio' && (row.model_candidate || row.contours || row.annotation_coordinates)) || (unit === '%' && (row.contours || row.model_candidate || row.annotation_coordinates)) || (['pixels', 'pixels²'].includes(unit) && row.research_candidate === true && Boolean(row.points || row.contours || row.annotation_coordinates))) && Number.isFinite(row.value) && (unit === 'degrees' ? row.value >= 0 && row.value <= 180 : row.value > 0) && row.unit === unit)
    .map((row) => ({ name: row.name, rows: [row], mean: row.value, standardDeviation: null }))
  if (!values.length) return null

  const observedMaximum = Math.max(...values.map((row) => row.mean + (row.standardDeviation || 0)))
  // Ratios are often below one; choose a scale from their magnitude so the bar remains readable.
  const ratioStep = 10 ** Math.floor(Math.log10(Math.max(observedMaximum * 1.15, 1e-9))) / 5
  const ceiling = unit === 'ratio'
    ? Math.ceil(observedMaximum * 1.15 / ratioStep) * ratioStep
    : Math.ceil(Math.max(observedMaximum, 1) * 1.15 / 10) * 10 || 10
  const width = Math.max(500, values.length * 145 + 100)
  const bottom = 210, top = 30, left = 65, right = width - 20
  const y = (value) => bottom - value / ceiling * (bottom - top)
  const step = (right - left) / values.length

  return <div className="mt-4 max-w-3xl rounded-lg border border-slate-200 bg-white p-4">
    <div className="mb-1 flex flex-wrap items-center justify-between gap-2"><h4 className="text-sm font-semibold text-slate-900">{title}</h4><span className="text-xs text-slate-500">{unit}</span></div>
    {(sourcePanel || sourceImage) && <img src={(sourcePanel || sourceImage).url} alt={`Source ultrasound for ${title}`} className="my-3 max-h-56 max-w-full bg-slate-950 object-contain" />}
    <p className="mb-3 text-xs text-slate-600">Annotation measurements · {values.reduce((count, row) => count + row.rows.length, 0)} observation(s) · review status shown below</p>
    <div className="overflow-x-auto"><svg viewBox={`0 0 ${width} 265`} role="img" aria-label={`${title}, ${unit}`} className="block h-auto w-full min-w-[400px] max-w-2xl">
      {Array.from({ length: 6 }, (_, index) => {
        const value = ceiling * index / 5
        return <g key={index}><line x1={left} x2={right} y1={y(value)} y2={y(value)} stroke="#e2e8f0"/><text x={left - 8} y={y(value) + 4} textAnchor="end" fontSize="11">{Number(value.toFixed(2))}</text></g>
      })}
      <line x1={left} x2={left} y1={top} y2={bottom} stroke="#475569"/><line x1={left} x2={right} y1={bottom} y2={bottom} stroke="#475569"/>
      {values.map((row, index) => {
        const barWidth = Math.min(64, step * 0.58)
        const x = left + step * (index + 0.5) - barWidth / 2
        const center = x + barWidth / 2
        const deviation = row.standardDeviation || 0
        const label = row.name.length > 20 ? `${row.name.slice(0, 18)}…` : row.name
        return <g key={`${row.name}-${index}`}>
          <title>{`${row.name}: mean ${row.mean.toFixed(2)} ${unit}; n=${row.rows.length}${row.standardDeviation === null ? '' : `; sample SD ${row.standardDeviation.toFixed(2)}`}`}</title>
          <rect x={x} y={y(row.mean)} width={barWidth} height={bottom - y(row.mean)} rx="3" fill={palette[index % palette.length]}/>
          {row.standardDeviation !== null && <g stroke="#0f172a" strokeWidth="1.5"><line x1={center} x2={center} y1={y(row.mean + deviation)} y2={y(Math.max(0, row.mean - deviation))}/><line x1={center - 6} x2={center + 6} y1={y(row.mean + deviation)} y2={y(row.mean + deviation)}/><line x1={center - 6} x2={center + 6} y1={y(Math.max(0, row.mean - deviation))} y2={y(Math.max(0, row.mean - deviation))}/></g>}
          <text x={center} y={y(row.mean + deviation) - 7} textAnchor="middle" fontSize="12">{row.mean.toFixed(2)}</text>
          <text x={center} y="228" textAnchor="middle" fontSize="10">{label}</text>
          <text x={center} y="243" textAnchor="middle" fontSize="10">n={row.rows.length} · {row.rows.every((item) => item.verified) ? 'approved' : 'unverified'}</text>
        </g>
      })}
      <text x="13" y="125" transform="rotate(-90 13 125)" textAnchor="middle" fontSize="11">{unit}</text>
    </svg></div>
    <p className="mt-2 text-xs text-slate-600">Each bar is one measurement. Standard deviation is withheld because independent repeated acquisitions are not identified. No reference interval is implied.{['pixels', 'pixels²'].includes(unit) && ' Pixel measurements are uncalibrated research values and cannot be interpreted as millimetres or mm².'}</p>
  </div>
}
