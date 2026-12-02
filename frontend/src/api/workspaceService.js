import api from './axios'
import { normalizeMedia } from './mediaAssets'

const pendingAnalyses = new Map()

export const workspaceService = {
  getSettings: async () => (await api.get('/settings')).data,
  getNextPatientId: async () => (await api.get('/settings/next-patient-id')).data,
  saveSettings: async (data) => (await api.put('/settings', data)).data,

  getReports: async (params = {}) => (await api.get('/clinical-reports', { params })).data,
  getReport: async (id) => (await api.get(`/clinical-reports/${id}`)).data,
  createReport: async (data) => (await api.post('/clinical-reports', data)).data,
  updateReport: async (id, data) => (await api.put(`/clinical-reports/${id}`, data)).data,
  deleteReport: async (id) => (await api.delete(`/clinical-reports/${id}`)).data,

  getTemplates: async () => (await api.get('/report-templates')).data,
  createTemplate: async (data) => (await api.post('/report-templates', data)).data,
  updateTemplate: async (id, data) => (await api.put(`/report-templates/${id}`, data)).data,
  deleteTemplate: async (id) => (await api.delete(`/report-templates/${id}`)).data,

  list: async (resource) => (await api.get(`/resources/${resource}`)).data,
  create: async (resource, data) => (await api.post(`/resources/${resource}`, data)).data,
  update: async (resource, id, data) => (await api.put(`/resources/${resource}/${id}`, data)).data,
  remove: async (resource, id) => (await api.delete(`/resources/${resource}/${id}`)).data,
  dicomCine: async (id) => (await api.get(`/fetal-ai/images/${id}/cine`)).data,
  analyseFetalCine: async (id, body) => (await api.post(`/fetal-ai/images/${id}/cine/function`, body)).data,
  trackFetalCine: async (id, frame, box) => (await api.post(`/fetal-ai/images/${id}/cine/track`, { frame, box })).data,
  dicomCineFrame: (id, frame) => api.getUri({url: `/fetal-ai/images/${id}/cine/frames/${frame}`}),
  traceFetalDoppler: async (id, points) => (await api.post(`/fetal-ai/images/${id}/spectral-trace`, { points })).data,
  measureFetalContours: async (id, body, token) => (await api.post(`/fetal-ai/images/${id}/contours`, body, token ? { headers: { Authorization: `Bearer ${token}` } } : {})).data,
  measureFetalChamber: async (id, body, token) => (await api.post(`/fetal-ai/images/${id}/chamber-contour`, body, token ? { headers: { Authorization: `Bearer ${token}` } } : {})).data,
  measureFetalChamberPair: async (id, body, token) => (await api.post(`/fetal-ai/images/${id}/chamber-area-comparison`, body, token ? { headers: { Authorization: `Bearer ${token}` } } : {})).data,
  saveChamberAnnotation: async (id, body, token) => (await api.post(`/fetal-ai/images/${id}/chamber-annotations`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  getChamberAnnotations: async (id, token) => (await api.get(`/fetal-ai/images/${id}/chamber-annotations`, { headers: { Authorization: `Bearer ${token}` } })).data,
  reviewChamberAnnotation: async (id, annotationId, token, body) => (await api.post(`/fetal-ai/images/${id}/chamber-annotations/${annotationId}/review`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  predictFetalLandmarks: async (id, body, token) => (await api.post(`/fetal-ai/images/${id}/landmark-prediction`, body, { headers: token ? { Authorization: `Bearer ${token}` } : {} })).data,
  exportLandmarkArchive: async (id, token) => (await api.get(`/fetal-ai/images/${id}/landmark-training/archive`, { responseType: 'blob', headers: { Authorization: `Bearer ${token}` } })).data,
  exportLandmarkLabels: async (id, token) => (await api.get(`/fetal-ai/images/${id}/landmark-training/labels`, { headers: { Authorization: `Bearer ${token}` } })).data,
  exportChamberTrainingDataset: async (token) => (await api.get('/fetal-ai/chamber-training/export', { responseType: 'blob', headers: { Authorization: `Bearer ${token}` } })).data,
  focusReviewBatch: async (token, split, offset) => (await api.get('/fetal-ai/chamber-training/batch', { params: { split, offset }, headers: { Authorization: `Bearer ${token}` } })).data,
  focusReviewSource: async (token, source_id) => (await api.get('/fetal-ai/chamber-training/source', { params: { source_id }, headers: { Authorization: `Bearer ${token}` } })).data,
  saveFocusReviewSource: async (token, source_id, body) => (await api.put('/fetal-ai/chamber-training/source', body, { params: { source_id }, headers: { Authorization: `Bearer ${token}` } })).data,
  decideFocusReviewSource: async (token, source_id, annotation_id, body) => (await api.post('/fetal-ai/chamber-training/source/review', body, { params: { source_id, annotation_id }, headers: { Authorization: `Bearer ${token}` } })).data,
  assignFetalIdentity: async (id, body, token) => (await api.put(`/fetal-ai/images/${id}/fetus`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  saveFetalPanelReview: async (id, region, body, token) => (await api.put(`/fetal-ai/images/${id}/panels/${region}/review`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  fetalPanelReviews: async (id, token) => (await api.get(`/fetal-ai/images/${id}/panels/reviews`, { headers: { Authorization: `Bearer ${token}` } })).data,
  reviewChamberClasses: async (id, token, body) => (await api.post(`/fetal-ai/images/${id}/chamber-classes/review`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  fetalIdentityHistory: async (id, token) => (await api.get(`/fetal-ai/images/${id}/fetus/history`, { headers: { Authorization: `Bearer ${token}` } })).data,
  measureFetalLandmarks: async (id, [start, end, reference], label, regionId, anatomicalView, token, correction = {}) => (await api.post(`/fetal-ai/images/${id}/landmark-distance`, { start, end, reference, label, region_id: regionId ?? null, anatomical_view: anatomicalView || '', ...correction }, token ? { headers: { Authorization: `Bearer ${token}` } } : {})).data,
  fetalVentricularRatio: async (id, left_mm, right_mm) => (await api.post(`/fetal-ai/images/${id}/ventricular-ratio`, { left_mm, right_mm })).data,
  fetalReviewHistory: async (id, token) => (await api.get(`/fetal-ai/images/${id}/reviews`, { headers: { Authorization: `Bearer ${token}` } })).data,
  fetalMeasurementHistory: async (id, token) => (await api.get(`/fetal-ai/images/${id}/measurements/review-history`, { headers: { Authorization: `Bearer ${token}` } })).data,
  reviewFetalMeasurement: async (id, measurementId, token, body) => (await api.post(`/fetal-ai/images/${id}/measurements/${measurementId}/review`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  saveFetalReview: async (id, token, body) => (await api.post(`/fetal-ai/images/${id}/reviews`, body, { headers: { Authorization: `Bearer ${token}` } })).data,
  fetalReferences: async () => (await api.get('/fetal-ai/reference-equations')).data,
  fetalZScore: async (id, body) => (await api.post(`/fetal-ai/scans/${id}/z-score`, body)).data,
  fetalAnalysis: async (id) => (await api.get(`/fetal-ai/images/${id}`)).data,
  fetalDataset: async (id) => (await api.get(`/fetal-ai/images/${id}/scientific-dataset`)).data,
  fetalDatasetCsv: (id) => api.getUri({ url: `/fetal-ai/images/${id}/scientific-dataset`, params: { format: 'csv' } }),
  analyseFetalImage(id, singleFourChamber = false, regionId = null) {
    const key = `${id}:${singleFourChamber}:${regionId || ''}`
    if (!pendingAnalyses.has(key)) {
      const request = api.post(`/fetal-ai/images/${id}/analyse`, null, { params: { single_four_chamber: singleFourChamber, region_id: regionId || undefined } })
        .then((response) => response.data)
        .finally(() => pendingAnalyses.delete(key))
      pendingAnalyses.set(key, request)
    }
    return pendingAnalyses.get(key)
  },
  classifyFetalImage: async (id, view) => (await api.put(`/fetal-ai/images/${id}/classification`, { view })).data,
  normalizeMedia: (record, fallback) => normalizeMedia(record, fallback, api.defaults.baseURL),
  uploadMedia: async (formData) => (await api.post('/media-upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } })).data,
}
