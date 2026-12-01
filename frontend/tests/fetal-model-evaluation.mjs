import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('renders released research reports and labels pilot evidence as file-slot only', async () => {
  const server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' })
  try {
    const { ResearchResults } = await server.ssrLoadModule('/src/components/FetalModelEvaluation.jsx')
    const load = (file) => JSON.parse(readFileSync(new URL(`../../backend/fetal_ai/research/${file}.json`, import.meta.url)))
    const pilot = load('fcu_slot_report')
    const audit = load('fh3k_audit')
    const html = renderToStaticMarkup(React.createElement(ResearchResults, { report: { slot_pilot: pilot, fh3k_audit: audit } }))
    assert.match(html, /Anatomical inference is disabled/)
    assert.match(html, /Held-out confusion matrix/)
    assert.ok(html.includes(`${(pilot.held_out_slot_accuracy * 100).toFixed(1)}%`))
    assert.ok(html.includes(`${audit.unique_grayscale_images} distinct grayscale images`))
  } finally {
    await server.close()
  }
})
