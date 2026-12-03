import { useState } from 'react'

const fields = [
  ['numerical_value', 'Value', 'number', { min: '0', step: 'any' }],
  ['unit', 'Unit', 'text', { maxLength: 8 }],
  ['reported_percentile', 'Percentile', 'number', { min: '0', max: '100', step: 'any' }],
  ['examination_date', 'Examination date', 'date', {}],
  ['gestational_weeks', 'Gestational weeks', 'number', { min: '10', max: '40' }],
  ['gestational_days', 'Additional days', 'number', { min: '0', max: '6' }],
]

export default function FetalMeasurementReview({ row, busy, onSave }) {
  const [error, setError] = useState('')

  const submit = async (event) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const payload = { review_status: form.get('review_status') }
    for (const [key, , type] of fields) {
      const input = String(form.get(key) ?? '').trim()
      const value = type === 'number' ? (input === '' ? null : Number(input)) : (input || (key === 'unit' ? '' : null))
      if (value !== (row[key] ?? (key === 'unit' ? '' : null))) payload[key] = value
    }
    if (Object.keys(payload).length > 1) {
      payload.reason = String(form.get('reason') || '').trim()
      if (!payload.reason) {
        setError('Enter a reason for the correction.')
        return
      }
    }
    setError('')
    try {
      await onSave(row, payload)
    } catch (err) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : 'Could not save the review. Check the values and try again.')
    }
  }

  return (
    <details className="min-w-28 whitespace-normal">
      <summary className="cursor-pointer text-teal-700">Review or correct</summary>
      <form className="mt-2 min-w-56 space-y-2" onSubmit={submit}>
        <fieldset disabled={busy} className="space-y-2">
          {fields.map(([key, label, type, constraints]) => (
            <label key={key} className="field-label">
              <span>{label}</span>
              <input className="field-control" name={key} type={type} defaultValue={row[key] ?? ''} {...constraints} />
            </label>
          ))}
          <label className="field-label">
            <span>Review status</span>
            <select className="field-control" name="review_status" defaultValue={row.review_status}>
              <option value="pending">Pending</option>
              <option value="confirmed">Confirmed</option>
              <option value="rejected">Rejected</option>
            </select>
          </label>
          <label className="field-label">
            <span>Reason for correction</span>
            <input className="field-control" name="reason" maxLength={500} />
          </label>
          <button type="submit" className="primary-button">Save review</button>
        </fieldset>
        {error && <p role="alert" className="text-xs text-rose-700">{error}</p>}
      </form>
      {row.review_history?.length > 0 && (
        <details className="mt-3 text-xs text-slate-600">
          <summary className="cursor-pointer">Review history</summary>
          <ul className="mt-2 space-y-2">
            {row.review_history.map((item) => (
              <li key={item.id}>
                <p>{item.created_at} · {item.updated_values.review_status}</p>
                {fields.map(([key, label]) => item.previous_values[key] !== item.updated_values[key] && (
                  <p key={key}>{label} · {item.previous_values[key] ?? 'Missing'} → {item.updated_values[key] ?? 'Missing'}</p>
                ))}
                {item.reason && <p>{item.reason}</p>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </details>
  )
}
