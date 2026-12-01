import { useEffect, useState } from 'react'
import api from '../api/axios'
import { Section } from './WorkspaceUI'

const percent = (value) => Number.isFinite(value) ? `${(100 * value).toFixed(1)}%` : 'Unavailable'

export function ResearchResults({ report }) {
  const pilot = report.slot_pilot
  const audit = report.fh3k_audit
  return <div className="space-y-4 text-sm">
    <ul>{Object.entries(report.models || {}).map(([name, status]) =>
      <li key={name}><strong>{name}</strong> · {status.availability} · {status.evaluation}</li>)}</ul>
    {pilot ? <div className="space-y-2">
      <h4 className="font-semibold">ResNet18 numbered file-slot pilot</h4>
      <p>These results measure numbered file-slot prediction. Anatomical inference is disabled for this pilot.</p>
      <p>{pilot.split_unit}</p>
      <p>Best validation slot accuracy {percent(pilot.best_validation_slot_accuracy)} · Held-out slot accuracy {percent(pilot.held_out_slot_accuracy)}</p>
      <ul>{['Training', 'Validation', 'Test'].map((name, i) =>
        <li key={name}>{name} · {pilot.split_counts[i]} folders · {pilot.image_counts[i]} images</li>)}</ul>
      <table className="text-left"><caption>Training history</caption>
        <thead><tr><th>Epoch</th><th>Training loss</th><th>Validation slot accuracy</th></tr></thead>
        <tbody>{pilot.history.map((epoch) => <tr key={epoch.epoch}><td>{epoch.epoch}</td>
          <td>{epoch.train_loss.toFixed(4)}</td><td>{percent(epoch.validation_slot_accuracy)}</td></tr>)}</tbody>
      </table>
      <table className="text-left"><caption>Held-out confusion matrix · actual rows, predicted columns</caption>
        <thead><tr><th>Actual slot</th>{pilot.classes.map((name) => <th key={name}>{name}</th>)}</tr></thead>
        <tbody>{pilot.confusion_matrix.map((row, i) => <tr key={pilot.classes[i]}><th>{pilot.classes[i]}</th>
          {row.map((value, j) => <td key={pilot.classes[j]}>{value}</td>)}</tr>)}</tbody>
      </table>
      <ul>{pilot.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
    </div> : <p>File-slot pilot report unavailable.</p>}
    {audit ? <div className="space-y-2">
      <h4 className="font-semibold">FH-3K release audit</h4>
      <p>{audit.image_file_count} images · {audit.unique_grayscale_images} distinct grayscale images · {audit.annotation_file_count} annotations · {audit.unique_annotation_files} distinct annotation files</p>
      <ul>{Object.entries(audit.cross_view_duplicate_groups).map(([group, count]) => <li key={group}>{group} · {count} duplicate groups</li>)}</ul>
      <ul>{Object.entries(audit.annotation_labels_by_directory).map(([view, labels]) =>
        <li key={view}>{view} · {Object.entries(labels).map(([label, count]) => `${label} ${count}`).join(', ')}</li>)}</ul>
      <p>Chamber training {audit.chamber_training_eligible ? 'eligible' : 'ineligible'} · Landmark training {audit.landmark_training_eligible ? 'eligible' : 'ineligible'} · Patient grouping {audit.patient_grouping_verified ? 'verified' : 'unverified'}</p>
      <p>{audit.note}</p>
    </div> : <p>FH-3K audit unavailable.</p>}
  </div>
}

export default function FetalModelEvaluation() {
  const [report, setReport] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api.get('/fetal-ai/research/model-evaluation', { signal: controller.signal })
      .then((response) => setReport(response.data))
      .catch((error) => { if (error.name !== 'AbortError') setFailed(true) })
    return () => controller.abort()
  }, [])
  return <Section title="Research model evaluation">
    {report ? <ResearchResults report={report} /> : <p role="status">{failed ? 'Research evaluation could not be loaded.' : 'Loading research evaluation…'}</p>}
  </Section>
}
