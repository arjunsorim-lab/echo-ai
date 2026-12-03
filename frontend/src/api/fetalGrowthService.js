import api from './axios'

export const fetalGrowthService = {
  createPregnancy: (payload) => api.post('/fetal-growth/pregnancies', payload).then((r) => r.data),
  getPregnancies: (patientId) => api.get(`/fetal-growth/patients/${patientId}/pregnancies`).then((r) => r.data),
  analyzeDocuments: (files) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    return api.post('/fetal-growth/analyze', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then((r) => r.data)
  },
  uploadDocuments: (pregnancyId, files, scanId) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    if (scanId) form.append('scan_id', scanId)
    return api.post(`/fetal-growth/pregnancies/${pregnancyId}/upload`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then((r) => r.data)
  },
  getMeasurements: (pregnancyId, signal) => api.get(`/fetal-growth/pregnancies/${pregnancyId}/measurements`, { signal }).then((r) => r.data),
  getAnalysis: (pregnancyId, examinationId, signal) => api.get(`/fetal-growth/pregnancies/${pregnancyId}/analysis`, {
    params: examinationId ? { examination_id: examinationId } : undefined,
    signal,
  }).then((r) => r.data),
  getDocuments: (pregnancyId, signal) => api.get(`/fetal-growth/pregnancies/${pregnancyId}/documents`, { signal }).then((r) => r.data),
  updateMeasurement: (measurementId, payload) => api.patch(`/fetal-growth/measurements/${measurementId}`, payload).then((r) => r.data),
}
