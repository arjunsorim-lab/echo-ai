export async function loadFetalRecord(service, pregnancyId, examination, signal, onResult, onError) {
  try {
    const [measurements, analysis, documents] = await Promise.all([
      service.getMeasurements(pregnancyId, signal),
      service.getAnalysis(pregnancyId, examination, signal),
      service.getDocuments(pregnancyId, signal),
    ])
    if (!signal.aborted) {
      onResult({ measurements: measurements.data || [], analysis: analysis.data, documents: documents.data || [] })
    }
  } catch (error) {
    if (!signal.aborted) onError(error)
  }
}
