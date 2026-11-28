import { test } from 'node:test'
import assert from 'node:assert/strict'
import { normalizeMedia } from '../src/api/mediaAssets.js'

test('normalizes upload and persisted image records for local and remote backends', () => {
  const image = normalizeMedia({ id: 3, filename: 'echo.png', path: 'uploads/echo.png' }, { type: 'image/png', size: 12 })
  assert.equal(image.name, 'echo.png')
  assert.equal(image.url, '/uploads/echo.png')
  assert.equal(image.type, 'image/png')
  assert.equal(normalizeMedia({ id: 3, name: 'echo.jpg', url: '/uploads/a.jpg', type: 'application/octet-stream' }, {}, 'https://example.test/api').url, 'https://example.test/uploads/a.jpg')
  assert.equal(normalizeMedia({ id: 3, name: 'echo.jpg', type: 'application/octet-stream' }).type, 'image/jpeg')
  assert.throws(() => normalizeMedia({ filename: 'echo.png' }), /ID/)
})

test('DICOM records use preview endpoint and retain original', () => {
  const image = normalizeMedia({ id: 5, name: 'echo.dcm', url: '/uploads/echo.dcm', type: 'application/octet-stream' })
  assert.equal(image.isDicom, true)
  assert.equal(image.url, '/api/media/5/dicom-preview')
  assert.equal(image.originalUrl, '/uploads/echo.dcm')
})

test('filters media to selected patient and visit without crossing patient records', async () => {
  const { mediaForContext } = await import('../src/api/mediaAssets.js')
  const media = [{ id: 1, patient_id: '109', visit_id: '157' }, { id: 2, patient_id: '110', visit_id: '160' }]
  assert.deepEqual(mediaForContext(media, 110, '160').map((item) => item.id), [2])
  assert.deepEqual(mediaForContext(media, 110, '157'), [])
  assert.deepEqual(mediaForContext(media, 110, '').map((item) => item.id), [2])
})
