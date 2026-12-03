import assert from 'node:assert/strict'
import test from 'node:test'
import { loadFetalRecord } from '../src/api/fetalRecordLoad.js'

test('late results and errors from superseded pregnancy or examination requests are ignored', async () => {
  const requests = new Map()
  const service = {
    async getMeasurements(id) { return { data: [id] } },
    async getDocuments(id) { return { data: [id] } },
    getAnalysis(id, exam) {
      return new Promise((resolve, reject) => requests.set(`${id}:${exam}`, { resolve, reject }))
    },
  }
  const visible = []
  const errors = []
  const select = (id, exam) => {
    const controller = new AbortController()
    const finished = loadFetalRecord(service, id, exam, controller.signal,
      (data) => visible.push(data), (error) => errors.push(error.message))
    return { controller, finished }
  }
  const oldPregnancy = select('1', 'previous')
  oldPregnancy.controller.abort()
  const oldExam = select('2', 'previous')
  oldExam.controller.abort()
  const current = select('2', 'current')
  requests.get('2:current').resolve({ data: 'current' })
  requests.get('1:previous').resolve({ data: 'previous pregnancy' })
  requests.get('2:previous').reject(new Error('previous examination failed'))
  await Promise.all([oldPregnancy.finished, oldExam.finished, current.finished])
  assert.deepEqual(visible, [{ measurements: ['2'], analysis: 'current', documents: ['2'] }])
  assert.deepEqual(errors, [])
})
