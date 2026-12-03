export function growthTimingMessage(issue) {
  if (issue?.code === 'interval_mismatch') {
    return `Growth rate unavailable. The dates are ${issue.date_interval_days} days apart, while the recorded gestational ages differ by ${issue.gestational_interval_days} days.`
  }
  if (issue?.code === 'dating_basis_mismatch') return 'Growth rate unavailable. The examinations use different gestational dating methods.'
  return ''
}
