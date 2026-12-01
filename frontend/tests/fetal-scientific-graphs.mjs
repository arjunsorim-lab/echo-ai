import assert from 'node:assert/strict'
import { test, after } from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const server = await createServer({ configFile: './vite.config.js', server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' })
const { default: Graphs, graphDefinitions } = await server.ssrLoadModule('/src/components/FetalScientificGraphs.jsx')
after(() => server.close())

// These records exist only in this test process and are never sent to the app.
const source = { id: 4, url: '/synthetic-ultrasound.png', name: 'synthetic image' }
const makeRecord = (name, unit, index) => ({
  measurement_id: `synthetic-${index}`, name, unit, value: 12 + index,
  image_id: 'synthetic-image', calibration: { mm_per_pixel_xy: [0.1, 0.1] },
  anatomical_view: 'Synthetic view', cardiac_phase: 'Synthetic phase',
  method: 'Synthetic method', source: 'Synthetic annotation',
  verified: true, decision: { state: 'approved' },
})

test('cardiac axis renders its source image and OCR observation', () => {
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [], axis: { value: 46.6, reference_min: 15, reference_max: 55 } }))
  assert.match(html, /Source ultrasound for cardiac axis/)
  assert.match(html, /46\.6°/)
  assert.match(html, /OCR · unverified/)
  assert.match(html, /Sample count: 1/)
})

test('uncalibrated pixel areas stay out of primary measurement graphs', () => {
  const candidate = { name: 'Left ventricle area', value: 120, unit: 'pixels²', points: [[1, 1], [20, 1], [1, 20]], anatomical_view: 'Four-chamber view', source: 'Manual contour', verified: false }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [candidate] }))
  assert.doesNotMatch(html, /aria-label="LV and RV area comparison, pixels²"/)
  assert.doesNotMatch(html, /120\.00/)
  assert.match(html, /Trace the LV and RV boundaries in the same four-chamber view/)
})

test('reviewed research pixel areas display as labelled research observations', () => {
  const candidate = { name: 'Left ventricle area', value: 120, unit: 'pixels²', research_candidate: true,
    contours: [[[1, 1], [20, 1], [1, 20]]], image_id: 7, region_id: 2,
    anatomical_view: 'Four-chamber view', cardiac_phase: 'diastole', method: 'Manual contour',
    source: 'Synthetic fixture only', verified: false }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [candidate] }))
  assert.match(html, /aria-label="LV and RV area comparison, pixels²"/)
  assert.match(html, /120\.00/)
  assert.match(html, /Pixel measurements are uncalibrated research values/)
  assert.match(html, /Synthetic fixture only/)
})

for (const [title, left, right] of [
  ['LV and RV area comparison', 'Left ventricle area', 'Right ventricle area'],
  ['LA and RA area comparison', 'Left atrium area', 'Right atrium area'],
]) {
  test(`${title} graphs dimensionless same-panel area ratios, not pixels`, () => {
    const ratioName = title.startsWith('LV') ? 'LV/RV area ratio' : 'LA/RA area ratio'
    const records = [{ name: ratioName, value: 1.2, unit: 'ratio', model_candidate: true, annotation_coordinates: { label_map: 'mask' }, image_id: 7, region_id: 2, anatomical_view: 'Four-chamber view', cardiac_phase: 'diastole', method: 'same-frame area ratio', verified: false }]
    const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records, contourReady: true }))
    assert.match(html, new RegExp(`aria-label="${title}, ratio"`))
    assert.match(html, /1\.20/)
    assert.doesNotMatch(html, /pixels²/)
  })
}

test('FOCUS ratio candidate renders its overlay without claiming approval', () => {
  const candidate = { name: 'Cardiothoracic area ratio', value: 24.4, unit: '%', model_candidate: true, overlay: '/synthetic-overlay.png', source: 'Synthetic model output', verified: false }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [candidate] }))
  assert.match(html, /Unverified FOCUS segmentation overlay/)
  assert.match(html, /24\.40/)
  assert.match(html, /unverified/)
})

test('cardiothoracic card exposes segmentation action and mask failure', () => {
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [], regions: [{ id: 2 }, { id: 3 }], focus: { status: 'Research inference complete', mask_relationship: 'not contained' } }))
  assert.match(html, /Confirm panel 2 as four-chamber and segment/)
  assert.match(html, /masks are not contained; no ratio is calculated/)
  assert.doesNotMatch(html, /aria-label="Cardiothoracic area ratio, %"/)
})

test('DPC output uses the published channel order and keeps image-specific correction controls', () => {
  const chamberSegmentation = { overlay: '/synthetic-mask.png', region_id: 2, mapping_source: 'Published paper', anatomical_channels: { 0: 'Left ventricle', 1: 'Left atrium', 2: 'Right ventricle', 3: 'Right atrium', 4: 'Background' }, channel_pixel_counts: { 0: 20, 1: 3, 2: 4, 3: 5, 4: 6 } }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [], chamberSegmentation }))
  assert.match(html, /DPC-MSGATNet chamber candidates/)
  assert.match(html, /Right ventricle · 2/)
  assert.match(html, /Model diagnostics/)
  assert.match(html, /Diagnostic numbered segmentation class pixel counts/)
  assert.match(html, /Clinician: review chamber masks for this image/)
  assert.match(html, /model class order is a research proposal/i)
})

test('evaluated five-class model locks its verified mapping during image review', () => {
  const segmentation = { overlay: '/synthetic-overlay.png', model_name: 'Reviewed chamber U-Net',
    mapping_locked: true, mapping_verified: true, mapping_source: 'Reviewed chamber annotation schema',
    anatomical_channels: { 0: 'Background', 1: 'Left ventricle', 2: 'Right ventricle', 3: 'Left atrium', 4: 'Right atrium' },
    channel_pixel_counts: { 0: 20, 1: 3, 2: 4, 3: 5, 4: 6 } }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [], chamberSegmentation: segmentation }))
  assert.match(html, /Reviewed chamber U-Net chamber candidates/)
  assert.match(html, /verified mapping/)
  assert.match(html, /<select[^>]*disabled=""/)
  assert.match(html, /Reject mask/)
})

test('both chamber cards display published class mapping and model evidence', () => {
  const segmentation = { overlay: '/synthetic-overlay.png', region_id: 2, diagnostics: { original_panel: '/original.png', preprocessed_panel: '/preprocessed.png', predicted_mask: '/mask.png', overlay: '/overlay.png', preprocessing: 'DPC input', text_cleanup: { method: 'OCR cleanup', regions: [[0, 0, 1, 1]], removed_pixels: 1 } }, anatomical_channels: { 0: 'Left ventricle', 1: 'Left atrium', 2: 'Right ventricle', 3: 'Right atrium', 4: 'Background' }, channel_pixel_counts: { 0: 20, 1: 3, 2: 4, 3: 5, 4: 6 }, anatomical_pixel_counts: { 'Left ventricle': 20, 'Left atrium': 3, 'Right ventricle': 4, 'Right atrium': 5 } }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [], regions: [{ id: 2, preview: '/synthetic-panel.png' }], chamberSegmentation: segmentation }))
  assert.equal((html.match(/alt="DPC segmentation overlay on the original panel"/g) || []).length, 1)
  assert.equal((html.match(/alt="Original selected ultrasound panel"/g) || []).length, 1)
  assert.match(html, /DPC-MSGATNet/)
  assert.equal((html.match(/<summary[^>]*>Model diagnostics<\/summary>/g) || []).length, 1)
})

test('same-frame ratios are drawable without millimetre calibration', () => {
  const records = [{ name: 'LV/RV area ratio', value: 1.1, unit: 'ratio', image_id: 4, panel_id: 2,
    anatomical_view: 'Four-chamber view', method: 'reviewed same-frame area ratio',
    annotation_coordinates: { label_map: 'same-synthetic-mask' }, verified: false }]
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records }))
  assert.equal((html.match(/aria-label="LV and RV area comparison, ratio"/g) || []).length, 1)
  assert.match(html, /1\.10/)
})

test('area comparison cards show the selected source panel and paired contour tools', () => {
  const panel = { id: 2, bounds: [0, 0, 100, 100], preview: '/panel-2.png' }
  const html = renderToStaticMarkup(React.createElement(Graphs, {
    image: source, metadata: { width: 100, height: 100, format: 'JPEG', spatial_regions: [] },
    panel, regions: [panel], anatomicalView: 'Four-chamber view', contourReady: true, records: [],
  }))
  assert.match(html, /Original panel 2 ultrasound/)
  assert.match(html, /Measure Left ventricle and Right ventricle/)
  assert.match(html, /Measure Left atrium and Right atrium/)
  assert.match(html, /Calculate comparison/)
  assert.match(html, /same-frame area ratio remains dimensionless/)
})

test('dimension, valve and vessel cards expose manual landmark tools on JPEGs', () => {
  const panel = { id: 2, bounds: [0, 0, 100, 100], preview: '/panel-2.png' }
  const html = renderToStaticMarkup(React.createElement(Graphs, {
    image: source, metadata: { width: 100, height: 100, format: 'JPEG', spatial_regions: [] },
    panel, anatomicalView: 'Four-chamber view', records: [],
  }))
  assert.match(html, /Left ventricular dimension/)
  assert.match(html, /Mitral annulus/)
  assert.match(html, /Pulmonary artery diameter/)
  assert.match(html, /Distanc.*pixels/)
  assert.match(html, /No spatial calibration is present/)
})

test('DPC chamber area ratios populate comparison graphs only with valid same-frame records', () => {
  const rows = [
    ['LV/RV area ratio', 5], ['LA/RA area ratio', 0.6],
  ].map(([name, value]) => ({ name, value, unit: 'ratio', image_id: 4, region_id: 2,
    anatomical_view: 'Four-chamber view', method: 'DPC-MSGATNet same-frame area ratio',
    annotation_coordinates: { label_map: 'one-synthetic-mask' }, model_candidate: true,
    overlay: '/dpc-overlay.png', verified: false }))
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: rows }))
  assert.equal((html.match(/aria-label="LV and RV area comparison, ratio"/g) || []).length, 1)
  assert.equal((html.match(/aria-label="LA and RA area comparison, ratio"/g) || []).length, 1)
  assert.match(html, /DPC-MSGATNet same-frame area ratio/)
  assert.match(html, /unverified/i)
})

test('ventricular and atrial cards use distinct pair overlays and reject stale image masks', () => {
  const segmentation = { image_id: 4, region_id: 2, quality_control: { measurements_eligible: true },
    review_action: 'identify',
    pair_overlays: { 'ventricular-area': '/ventricles.png', 'atrial-area': '/atria.png' },
    measurement_status: 'Research candidate', model_name: 'Test model' }
  const panel = { id: 2, bounds: [0,0,100,100], preview: '/panel2.png' }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, panel, regions: [panel],
    contourReady: true, anatomicalView: 'Four-chamber view', chamberSegmentation: segmentation, records: [] }))
  assert.match(html, /src="\/ventricles\.png" alt="Left ventricle and Right ventricle segmentation overlay"/)
  assert.match(html, /src="\/atria\.png" alt="Left atrium and Right atrium segmentation overlay"/)
  const stale = renderToStaticMarkup(React.createElement(Graphs, { image: { ...source, id: 99 }, panel, regions: [panel],
    chamberSegmentation: segmentation, records: [] }))
  assert.match(stale, /No valid pair-specific overlay is available/)
  assert.doesNotMatch(stale, /alt="Left ventricle and Right ventricle segmentation overlay"/)
  assert.doesNotMatch(stale, /alt="Left atrium and Right atrium segmentation overlay"/)
  const stalePanel = renderToStaticMarkup(React.createElement(Graphs, { image: source,
    panel: { id: 3, preview: '/panel3.png' }, regions: [{ id: 2 }, { id: 3 }],
    chamberSegmentation: segmentation, records: [] }))
  assert.doesNotMatch(stalePanel, /src="\/ventricles\.png"/)
  assert.doesNotMatch(stalePanel, /src="\/atria\.png"/)
  const unreviewed = renderToStaticMarkup(React.createElement(Graphs, { image: source, panel,
    regions: [panel], chamberSegmentation: { ...segmentation, review_action: undefined }, records: [] }))
  assert.doesNotMatch(unreviewed, /src="\/ventricles\.png"/)
  assert.doesNotMatch(unreviewed, /src="\/atria\.png"/)
})

test('quality-flagged model ratios never appear as comparison bars', () => {
  const record = { name: 'LV/RV area ratio', value: 93.6, unit: 'ratio', model_candidate: true,
    image_id: 4, region_id: 2, anatomical_view: 'Four-chamber view',
    annotation_coordinates: { label_map: 'synthetic' }, quality_flags: ['Dominant mask class'], verified: false }
  const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: [record] }))
  assert.doesNotMatch(html, /aria-label="LV and RV area comparison, ratio"/)
  assert.doesNotMatch(html, /93\.60/)
})

for (const definition of graphDefinitions) {
  test(`${definition.title} renders saved synthetic measurements`, () => {
    const records = definition.names.slice(0, 2).map((name, index) => makeRecord(name, definition.unit, index))
    const html = renderToStaticMarkup(React.createElement(Graphs, { image: source, records }))
    assert.ok(html.includes(`Source ultrasound for ${definition.title}`))
    assert.ok(html.includes(`aria-label="${definition.title}, ${definition.unit}"`))
    assert.ok(html.includes('12.00'))
    assert.ok(html.includes('n=1'))
    assert.ok(!html.includes('sample SD'))
    const rejected = renderToStaticMarkup(React.createElement(Graphs, { image: source, records: records.map((row) => ({ ...row, decision: { state: 'rejected' } })) }))
    assert.ok(rejected.includes(definition.needs))
    assert.ok(!rejected.includes(`aria-label="${definition.title}, ${definition.unit}"`))
  })
}

test('FOCUS comparison displays actual distribution inputs and withholds an invalid marker', () => {
  const focus = {
    region_id: 2, overlay: '/focus-overlay.png', cardiothoracic_area_ratio: 0.24,
    diagnostics: {
      original_panel: '/original.png', preprocessed_panel: '/preprocessed.png',
      predicted_mask: '/mask.png', overlay: '/diagnostic-overlay.png',
      preprocessing: 'FOCUS grayscale, 128×128 aspect-preserving letterbox, pixel values [0,1]',
      text_cleanup: { method: 'OCR margin cleanup', regions: [[0, 0, 1, 1]], removed_pixels: 1 },
    },
    developer_diagnostics: { cardiac_area_pixels: 120, thoracic_area_pixels: 500, mask_shape: [100, 100], heart_outside_fraction: 0 },
    reference: { counts: [2, 3], edges: [18, 22, 27], n: 5, mean: 23, sample_sd: 2 },
    metrics: { heart_dice: 0.75, thorax_dice: 0.83, test_images: 5 },
  }
  const render = (result) => renderToStaticMarkup(React.createElement(Graphs, {
    image: source, records: [], focus: result, regions: [{ id: 2, preview: '/panel2.png' }],
  }))
  const html = render(focus)
  assert.match(html, /Original selected ultrasound panel/)
  assert.match(html, /FOCUS grayscale/)
  assert.match(html, /Predicted segmentation mask/)
  assert.match(html, /Source coordinates are preserved/)
  assert.match(html, /Unverified cardiothoracic area ratio 24\.00%/)
  assert.match(html, /FOCUS mean 23\.00%/)
  assert.match(html, /Model diagnostics/)
  assert.match(html, /Diagnostic mask pixels: heart 120 · thorax 500/)
  assert.doesNotMatch(html, /Cardiac area 120 pixels²/)
  assert.match(html, /heart Dice 0\.750/)
  assert.match(html, /<title>Uploaded image candidate<\/title>/)
  const withheld = render({ ...focus, cardiothoracic_area_ratio: null, research_candidate_ratio: 0.24, flags: ['Clipped mask'] })
  assert.match(withheld, /Image ratio withheld because the predicted masks failed quality checks/)
  assert.match(withheld, /Clipped mask/)
  assert.doesNotMatch(withheld, /<title>Uploaded image candidate<\/title>/)
})
