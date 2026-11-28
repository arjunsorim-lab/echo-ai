import { useEffect, useState } from 'react'
import { workspaceService } from '../api/workspaceService'
import { Section } from './WorkspaceUI'

export default function FetalReferenceCalculator({ scanId }) {
  const [equations, setEquations] = useState(null)
  const [reference, setReference] = useState('')
  const [value, setValue] = useState('')
  const [inputs, setInputs] = useState({})
  const [result, setResult] = useState(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const selected = equations?.find((item) => item.id === reference)
  const fields = Object.keys(selected?.input_ranges || {}).filter((key) => key !== 'gestational_days')

  useEffect(() => {
    let active = true
    workspaceService.fetalReferences().then((response) => {
      if (active) setEquations(response.data)
    }).catch(() => { if (active) setMessage('Could not load the reference configuration.') })
    return () => { active = false }
  }, [])

  async function calculate() {
    setResult(null)
    setMessage('')
    setBusy(true)
    try {
      const response = await workspaceService.fetalZScore(scanId, { reference_id: reference,
        value: Number(value), units: selected.units,
        biometrics: Object.fromEntries(fields.map((key) => [key, Number(inputs[key])])),
      })
      setResult(response.data)
    } catch (error) {
      setMessage(error.response?.data?.detail || 'Unable to calculate this Z-score.')
    } finally {
      setBusy(false)
    }
  }

  return <Section title="Fetal biometric Z-score">
    {!scanId && <p className="text-sm">Save the examination with its gestational age before calculating a Z-score.</p>}
    {equations?.length === 0 && <p className="text-sm">Pending clinical configuration. No approved reference equations are installed.</p>}
    {scanId && equations?.length > 0 && <>
      <label className="field-label">Reference<select className="field-control" value={reference} onChange={(event) => {
        setReference(event.target.value); setValue(''); setInputs({}); setResult(null)
      }}>
        <option value="">Select an equation</option>
        {equations.map((equation) => <option value={equation.id} key={equation.id}>{equation.id} · {equation.version}</option>)}
      </select></label>
      {selected && <>
        <p className="text-sm">{selected.source} · {selected.population}</p>
        <label className="field-label">Measurement ({selected.units})<input className="field-control" type="number" step="any" value={value} onChange={(event) => { setValue(event.target.value); setResult(null) }} /></label>
        {fields.map((key) => <label className="field-label" key={key}>{key}<input className="field-control" type="number" step="any" value={inputs[key] ?? ''} onChange={(event) => {
          setInputs({ ...inputs, [key]: event.target.value }); setResult(null)
        }} /></label>)}
        <button type="button" className="secondary-button" disabled={busy || !value || fields.some((key) => !inputs[key])} onClick={calculate}>Calculate Z-score</button>
      </>}
    </>}
    {result && <p role="status">Z-score {result.z_score.toFixed(2)} · {result.gestational_days} gestational days · {result.source} · {result.version} · unverified</p>}
    {message && <p role="alert">{message}</p>}
  </Section>
}
