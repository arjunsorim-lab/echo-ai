// Normalize saved records and upload responses before they reach the viewer.
export function normalizeMedia(record, fallback = {}, apiBase = '/api') {
  if (!record || record.id == null) throw new Error('The upload response did not include a media record ID.')
  const name = record.name || record.filename || fallback.name || 'Unnamed file'
  const dicom = /\.dcm$/i.test(name) || record.type === 'application/dicom'
  let type = record.type || fallback.type || ''
  if (!type || type === 'application/octet-stream') {
    if (/\.png$/i.test(name)) type = 'image/png'
    else if (/\.jpe?g$/i.test(name)) type = 'image/jpeg'
    else if (/\.(mp4|mov|webm)$/i.test(name)) type = `video/${name.split('.').pop().toLowerCase() === 'mov' ? 'quicktime' : name.split('.').pop().toLowerCase()}`
  }
  const backend = /^https?:\/\//i.test(apiBase) ? apiBase.replace(/\/api\/?$/, '') : ''
  const resolve = (url) => url && /^\/?uploads\//.test(url) ? `${backend}/${url.replace(/^\//, '')}` : (url || '')
  const originalUrl = resolve(record.url || record.data_url || record.path)
  return { ...record, name, type, size: record.size ?? fallback.size ?? 0, originalUrl,
    url: dicom ? `${apiBase.replace(/\/$/, '')}/media/${record.id}/dicom-preview` : originalUrl, isDicom: dicom }
}

// The viewer must use the same patient and visit boundaries as research analysis.
export function mediaForContext(assets, patientId, visitId) {
  return assets.filter((item) =>
    (!patientId || String(item.patient_id) === String(patientId)) &&
    (!visitId || String(item.visit_id) === String(visitId)))
}
