# Fetal scientific analysis changes

## Persistence and fetus isolation integration check

File: `backend/tests/test_fetal_persistence_integration.py`.

Relevant code:

```python
rejected = await client.post(base + f'/measurements/{original}/review',
                             json={'state': 'approved', 'reason': 'no credential'})
self.assertEqual(rejected.status_code, 401)
```

How it works: An HTTP client calls the real FastAPI routes. The test provisions a test-only reviewer token and substitutes an isolated in-memory collection for MongoDB. It saves a contour, corrects it, retrieves history, approves and rejects records, and corrects a panel label. It switches between two fetus assignments and checks JSON and CSV isolation.

Why it was needed: Previous tests mocked reviewer authentication and individual database calls. This test exercises the route and authentication flow together without changing patient records.

Scientific purpose: Preserve annotation and reviewer provenance and prevent cross-fetus use of saved measurements.

Expected output: Unauthorized approval returns 401. Fetus B does not receive fetus A's measurement in JSON, CSV or review history. Returning to fetus A retrieves its history.

Test result: The integration test passed; the complete fetal backend suite passed 19 tests. The test uses a substitute collection, not a running MongoDB service, and it does not test browser refresh or all annotation types. Existing tests emitted SQLite resource warnings.

Remaining limitations: Live MongoDB persistence, concurrent paired-contour updates, frontend annotation editing and page-refresh retrieval still require integration testing. Legacy paired contour records saved before individual measurement records may not appear in dataset export.

## Review correction

File: `frontend/src/components/FetalReview.jsx`

Function or component: `saveCorrection` in `FetalReview`.

Previous problem: The function used `result` before it was declared. Every attempt to save a correction failed before the request reached the server.

Code changed: Moved `const result = entry.result` above the first use.

How the new code works: Both paired contours and individual landmark or chamber corrections can read the original saved measurement before building their request.

Why this change was needed: The review workflow must be able to send corrections for recalculation and retain the original measurement history.

NumPy or PyTorch concept used: None in this frontend change. The existing backend recalculates the measurement.

Scientific purpose: Preserve the relationship between revised image annotations and their derived measurement.

Expected frontend output: A correction request can be sent; the result or an error is displayed in Cardiologist review.

Test result: Frontend production build passed. Live authenticated correction has not been verified.

Remaining limitations: Authenticated storage and reviewer configuration are required. Paired contour updates need further review for atomic persistence.

## Checklist

- [ ] Anatomical recognition, panel review and persistence verified end to end
- [ ] All requested annotation and measurement workflows verified
- [ ] Dataset completeness and fetus isolation verified
- [ ] All requested graphs and synthetic fixtures implemented and verified
- [ ] Reference and longitudinal workflows verified
- [ ] Model validation workflow verified against genuine labelled data
- [ ] Browser workflow and regression checks completed

### Seven graph workflows

- [x] Cardiac axis graph rendered with an isolated OCR fixture.
- [x] Cardiothoracic area ratio graph rendered with an isolated saved-record fixture.
- [x] LV and RV area graph rendered with isolated saved-record fixtures.
- [x] LA and RA area graph rendered with isolated saved-record fixtures.
- [x] Ventricular dimension graph rendered with isolated saved-record fixtures.
- [x] Valve diameter graph rendered with isolated saved-record fixtures.
- [x] Great vessel diameter graph rendered with isolated saved-record fixtures.
- [x] Seven frontend graph tests and production build passed.

The fixtures verify React rendering in isolation. They do not verify live authenticated storage, annotation interaction, clinical accuracy, or browser behavior.

## Seven scientific graph workflows

File: `frontend/src/components/FetalScientificGraphs.jsx`. Function: `FetalScientificGraphs`.

Relevant code: `const eligible = records.filter((row) => definition.names.includes(row.name) && row.unit === definition.unit && row.measurement_id && row.calibration && row.decision?.state !== 'rejected' && Number.isFinite(row.value) && row.value > 0)`.

How and why: Each definition lists the names and units produced by the existing measurement endpoints. Only saved, calibrated, non-rejected numeric records are graphed. Records are separated by view, cardiac phase, method and reference protocol. Each graph shows its source image or explains the missing inputs. Saved landmark-angle candidates and the printed OCR axis are displayed separately.

Scientific purpose: Link a graph to its anatomical source and avoid treating incompatible measurements as the same observation. OCR remains explicitly unverified.

NumPy or PyTorch: Neither is used in this React component; the existing backend supplies calculated values.

Expected output: Seven named cards. A card displays actual eligible values and the source ultrasound, or the annotations and calibration needed to display a graph.

Test result: Seven synthetic rendering fixtures passed. Live review storage and browser interaction were not tested.

File: `frontend/src/components/FetalScientificAnalysis.jsx`. Function: `FetalScientificAnalysis`.

Relevant code: `<FetalScientificGraphs image={image} axis={axisMeasurement} records={savedMeasurements} />`.

How and why: The existing page passes its currently selected image, OCR result, and fetus-scoped review history into the graph cards. Superseded records are removed by the existing page logic.

Scientific purpose: Keep graph data connected to its source image and measurement review status.

Test result: Production build passed. The fixture suite tests the graph component directly; live retrieval was not tested.

File: `frontend/src/components/ScientificBarChart.jsx`. Function: `ScientificBarChart`.

Relevant code: `records.filter((row) => row.measurement_id && row.decision?.state !== 'rejected' && row.calibration && Number.isFinite(row.value) && row.value > 0 && row.unit === unit)`.

How and why: Charts now display saved unreviewed candidates as well as approved measurements, label their status, and exclude rejected entries. The component shows a source image above the graph. It withholds standard deviation because the existing records do not establish independent repeated acquisitions.

Scientific purpose: Present actual candidates without implying approval or creating uncertainty estimates from unrelated frames.

Test result: Seven synthetic graph rendering tests passed.

File: `frontend/tests/fetal-scientific-graphs.mjs`. Function: seven Node test cases.

Relevant code: `renderToStaticMarkup(React.createElement(Graphs, { image: source, records }))`.

How and why: The tests render each graph with isolated synthetic records and check its source image, value, unit and sample count. They also check that rejected records produce input guidance. Synthetic values are never sent to the application.

Test result: `node --test tests/fetal-scientific-graphs.mjs`: 7 passed. `npm run build`: passed with the existing bundle-size warning.

## Phase 1: calibration and anatomical calculations

File and function: `backend/fetal_ai/measurements.py`, `validated_spacing`, `chamber_area`, `contour_measurement`, and `cardiac_axis_degrees`.

Code changed: `spacing = np.asarray(region.get('mm_per_pixel_xy', []), dtype=float)` followed by checks for two finite positive numbers. The cardiac-axis vector calculation also checks both vectors before using `np.dot` and `np.arctan2`.

How and why: The code rejects missing, zero, negative, or non-finite pixel spacing before multiplying polygon area by the pixel dimensions. It rejects invalid vectors before calculating an angle. This prevents invalid calibration from becoming an area in square millimetres.

Scientific purpose: Calibrated area requires valid horizontal and vertical pixel spacing. The angle is a geometric candidate and still requires a clinically approved directional protocol.

Expected output: Invalid calibration or vectors produce an error rather than a numerical result.

Test result: Seven focused tests passed, including synthetic invalid spacing and vector cases.

File and function: `frontend/src/components/FetalScientificAnalysis.jsx`, ventricular ratio effect.

Code changed: `comparableVentricles` requires matching image, panel, view, calibration and millimetre units before requesting a ratio.

How and why: Both dimensions must come from the same measurement context before they are divided. This reduces the risk of combining unrelated annotations.

NumPy or PyTorch concept: NumPy arrays, finite checks, vector norms and dot products. No model operation was changed.

Expected output: A candidate ratio appears only for compatible annotations; clinician review remains necessary.

Test result: Frontend production build passed. Browser verification pending.

## Phase 2: dataset fields

File and function: `backend/fetal_ai/routes.py`, `scientific_dataset`.

Code changed: Added `fetus_id`, `panel_id`, `anatomical_structure`, and `annotation_coordinates` to the JSON and CSV columns. The fetus identifier comes from the already scoped saved record; source OCR has no assigned fetus in this export.

How and why: Coordinates and panel identifiers identify the evidence behind a value. The fetus identifier distinguishes records from different fetuses. A missing structure is left empty rather than guessed.

NumPy or PyTorch concept: None; the existing Pandas DataFrame organizes the records.

Scientific purpose: Keep provenance beside values when exporting results.

Expected output: The dataset and CSV include the new columns where the saved data supplies them.

Test result: Two existing dataset tests passed. A live multi-fetus storage test remains outstanding.

## Phase 3: graph source and valve groups

File and function: `frontend/src/components/FetalScientificAnalysis.jsx`, `graphFamily` and Scientific Graphs.

Code changed: The selected source image is shown above available graphs. Mitral and tricuspid measurements use a separate group from aortic and pulmonary valve measurements.

How and why: The image gives the reader visual context; valve groups preserve the distinction between the two comparisons. Graphs still require existing reviewed and calibrated records.

Scientific purpose: Help a reviewer associate a graph with its source and avoid combining unrelated valve measurements.

NumPy or PyTorch concept: None; React renders the existing measurement records.

Expected output: The source image and appropriate chart groups appear when eligible measurements exist.

Test result: Frontend production build passed. Individual graph fixtures and browser verification remain outstanding.

## Phase 4: regression checks

The fetal backend test suite passed 18 tests, including the new calibration tests. The production frontend build passed with the existing bundle-size warning. Live authenticated persistence and full browser workflow have not been checked.

## Final integration checks

In `backend/fetal_ai/routes.py`, the paired contour endpoint saves all three calculated measurements and the contour summary with one MongoDB update.

```python
updated = collection.update_one(query, {
    '$push': {'chamber_contour_history': {'$each': events}, 'contour_history': document},
    '$set': {'contours': document},
})
```

The query checks the current fetus assignment and blocks corrections if any previous measurement ID has already been replaced. One update keeps the records together if two requests arrive at the same time. Saving evidence leaves its verification status unchanged.

In `backend/tests/test_fetal_persistence_integration.py`, the real MongoDB test sends the same correction twice concurrently and expects one success and one conflict.

```python
self.assertEqual(sorted([first.status_code, second.status_code]), [200, 409])
```

This test checks that only one correction becomes current, then reads the saved values through the dataset endpoint. The contour unit test now inspects the single database write for all three records.

- Backend suite with a temporary loopback MongoDB instance passed 19 tests. The HTTP fixture supplied simulated image metadata and used real MongoDB for authenticated writes and retrieval.
- Seven isolated graph rendering tests passed. The production build passed with the existing bundle size warning.
- The existing JPEG produced nine montage panels and OCR read 46.6° with the printed 15°–55° interval.
- Chrome reached Images & DICOM. The fixture patient selector did not resolve, so the full browser workflow, including refresh and retrieval, remains unverified.
- These checks cover software behavior. Clinical validation requires independent evidence.

## Final verification rerun

File: `backend/tests/test_fetal_persistence_integration.py`.

Relevant code:

```python
superseded_ids = set(condition.get('$nin', []))
if any(row.get('supersedes') in superseded_ids
       for row in doc.get('chamber_contour_history', [])):
    return SimpleNamespace(matched_count=0)
```

How it works: The isolated Mongo test double evaluates the same `$nin` condition used by the route to prevent two requests from correcting the same saved contour at once. This keeps the concurrency test aligned with the production database query.

## Complete isolated browser workflow

The earlier statement that the full browser flow was unverified is superseded by the end-to-end run below. I used a temporary SQLite database, a temporary MongoDB instance, and a temporary frontend/backend on ports 3001/8003. The existing local application and its records were left untouched.

Browser workflow: Uploaded the supplied `fetal_echo_image.jpeg` into a disposable patient/visit. The page displayed nine montage regions and extracted the printed cardiac axis as 46.6° with a 15°–55° source interval, marked unverified. Selected Panel 5, assigned the fixture image to a synthetic fetus, corrected its view to “Short-axis views,” saved panel review, refreshed the page, and retrieved the same reviewer, reason, label and timestamp.

Annotation and calculation: Uploaded an explicitly synthetic calibrated DICOM phantom to the same isolated record, drew heart and thorax contours in the browser, and saved them. The backend used the DICOM calibration and NumPy contour calculation to produce cardiac area 665.16 mm², thoracic area 3958.00 mm², and cardiothoracic area ratio 16.8055%. These values belong only to the synthetic test phantom; they are not measurements from the supplied fetal image.

Review and graph: The temporary authorized test reviewer approved the three phantom measurements with a reason identifying the test as synthetic. The browser displayed the cardiothoracic ratio graph from the saved record (n=1, no standard deviation). The other six graph cards displayed their missing-input requirements. Reloading and reopening the test image restored saved measurements, reviewer decisions, source contours and the graph.

Export/API: Downloaded the CSV through the page and checked its three rows, including measurement values, units, synthetic fetus ID, approval state and reviewer. API checks confirmed nine JPEG montage regions, the unverified OCR axis, the saved synthetic measurements, the saved panel review, and the persisted measurement review history. The browser run used an isolated authorized test account; it does not establish cardiologist review or clinical approval.

Test results (rerun after the browser check): backend suite `python -m pytest tests -q`: 19 passed, with two existing FastAPI lifecycle deprecation warnings. Seven graph fixture tests `node --test tests/*.mjs`: 7 passed. Frontend production build `npm run build`: passed with the existing 1.06 MB bundle-size warning. The browser workflow above passed in the temporary local stack. The model checkpoint was unavailable in this temporary stack, so the image workflow verified montage/OCR and manual annotations rather than AI inference. The CSV downloaded through the browser contained the three saved phantom measurements with units, fetus ID, approval state and reviewer.

Remaining external work: Clinical validation cannot be completed by software tests. It requires qualified fetal cardiologists, representative expert-labelled cases, and an approved measurement/reference protocol. No clinical accuracy or model approval is claimed.

## Graph headings show current measurements

## DPC-MSGATNet research investigation

### Numbered output and image-specific review

Chamber card follow-up: `FetalScientificGraphs` now displays the extracted source panel, DPC segmentation overlay and actual numbered pixel counts inside both chamber comparison cards, without assigning unverified LV/RV/LA/RA names. In `FetalScientificAnalysis`, selecting a panel as a four-chamber view starts the existing analysis request. This is not fully automatic view identification. Synthetic graph fixtures passed 15/15, focused backend tests passed 3/3, and the production build passed with its existing bundle-size warning. Browser verification was blocked because the browser access host was unavailable. The running backend on port 8002 predates the DPC endpoint and must be restarted with the research startup script. The author-provided numeric chamber mapping remains unverified; the cards cannot truthfully report named chamber measurements without an authorised image-specific review.

Follow-up: the chamber comparison cards now expose the existing four-chamber segmentation action and link directly to image-specific class review when numbered masks are available. A missing DPC result after segmentation reports that the backend needs restarting. Reviewed chamber counts from the same label map are grouped together even if phase was not recorded; counts from different masks, panels, images or review states remain separate. This does not infer the anatomical class mapping. The currently running port 8002 process predates the chamber endpoint, does not have `ECHO_FETAL_CHAMBER_CHECKPOINT`, and does not expose reviewer/MongoDB configuration. Frontend graph tests passed 14/14, focused backend tests passed 3/3, and the production build passed with its existing bundle warning. The updated controls were not browser-tested in this follow-up.

`backend/run-fetal-research.sh` exports `ECHO_FETAL_CHAMBER_CHECKPOINT` pointing to the existing author checkpoint. `routes.analyse` calls `segment_unlabelled(frame, checkpoint)` only after explicit four-chamber panel confirmation, stores the original-panel label PNG and pixel counts, and returns a coloured overlay. `chamber_segmentation.research_overlay` blends actual PyTorch class predictions with the image using NumPy; index 0 is left uncoloured without identifying it as background. Counts use string keys because MongoDB rejects integer document keys; the initial isolated browser run exposed that error, and a rerun passed after correction.

### FOCUS comparison and class-mapped chamber graph verification

The supplied FOCUS program now runs from the confirmed panel's source crop, and the cardiothoracic card distinguishes its raw mask ratio from the quality-gated result. A thorax mask touching the panel boundary is flagged as possibly clipped; the page labels its 19.88% ratio as an unverified research candidate and does not call it a clinical measurement. The card also shows the selected image crop, overlay, FOCUS reference distribution (n=50, mean 23.41%, sample SD 3.37 percentage points), and the supplied evaluation metrics.

For DPC-MSGATNet, the documented channel order is displayed as a provisional mapping and remains subject to image-specific reviewer correction. On the actual uploaded image, the app displayed mapped model areas (LV 19,949; LA 187; RV 423; RA 338 pixels²) and passed those records to the existing LV/RV and LA/RA graph cards. These raw predictions remain unverified research candidates; the large class-0 region is a visible quality concern and must not be treated as a validated chamber boundary. Source: [DPC-MSGATNet paper](https://doi.org/10.1007/s40747-023-00968-x).

In `backend/fetal_ai/measurements.py`, `research_area_ratio` calculates the candidate with NumPy after checking positive areas, heart smaller than thorax, and mask containment. In `backend/fetal_ai/focus_comparison.py`, the candidate is retained separately from the quality-gated ratio so the UI can show both the value and the clipping flag. `FetalScientificAnalysis.jsx` adds FOCUS areas and mapped DPC class areas to the measurement table and graph inputs. `FetalScientificGraphs.jsx` renders the ratio marker and comparison cards from those dynamic records. The graph fixture assertions were aligned with the published mapping copy, and the test fixture now supplies the area labels it checks.

Live Chrome verification used the existing `fetal_echo_image.jpeg` record and the user-confirmed Panel 2. The browser showed nine montage panels; source OCR returned 46.6° and the printed 15°–55° interval; inference displayed the FOCUS masks and DPC numbered overlay; FOCUS areas were 2,224 and 11,187 pixels², with a 19.88% research candidate; and the LV/RV and LA/RA graphs displayed the image-specific DPC values. The thorax edge warning remained visible. Browser console showed only existing React Router future-flag warnings.

Verification after the fixes: focused backend tests `python -m pytest tests/test_fetal_research_tools.py tests/test_chamber_segmentation.py -q` passed 8/8; graph tests `node --test tests/fetal-scientific-graphs.mjs` passed 17/17; `npm run build` passed with the existing >500 kB bundle warning. This verifies software flow and rendering only. The model predictions and OCR are not clinically validated.

`FetalScientificGraphs` displays the overlay and dynamic class counts as unverified research output. An authorised reviewer can assign the five numeric classes for one image, including background, using `review_chamber_classes`. The endpoint checks distinct class assignments, reviewer credentials, a reason, current fetus assignment and nonempty masks; it counts pixels with NumPy and saves four unverified candidate records and an audit event. It does not auto-approve any measurement or establish a global class mapping. Re-identification supersedes the earlier records for the same panel. The existing annotation tool can provide manually redrawn contours; direct editing of a predicted pixel mask is not implemented. The current review form cannot approve uncalibrated pixel measurements.

The supplied JPEG was uploaded into a disposable SQLite/MongoDB instance. In the browser, selecting its source-labelled panel 2 and running segmentation succeeded after the MongoDB key fix. The page showed an overlay and counts `0:19949, 1:187, 2:423, 3:338, 4:410` pixels² for the extracted 143×149 panel. These counts reflect the app's current crop and can differ from independently cropped test files. The clinical class identities remain unknown. Isolated API integration tests covered authorised identification, invalid duplicate classes, remapping, persistence and fetus isolation; no clinician identified the real image during the browser check. Focused backend tests passed 5/5; graph tests passed 13/13; production build passed with its existing bundle-size warning. Existing patient data and the running production-like backend were not changed. Restart the research backend to load the new endpoint and checkpoint setting.

File: `backend/fetal_ai/chamber_segmentation.py`; functions `load_model` and `segment_unlabelled`. The official MIT-licensed architecture is retained in `backend/fetal_ai/dpc_msgatnet/`, including its licence. The author-provided checkpoint is stored outside the repository at `~/echo-ai-models/dpc-msgatnet/author-checkpoint.pth` (SHA-256 `71c0a03ef653d153976c02d32c004c4df34ef32af43e3e251a5649db90ff8aa8`). The weights loaded strictly with `torch.load(..., weights_only=True)` on CPU; the adapter uses the original 224×224 nearest-neighbour RGB resize, scales values to [-1, 1], and selects output indices with PyTorch `argmax`. NumPy counts each index and nearest-neighbour resizing returns them to the source image coordinates.

Actual output: official `000731.jpg` produced tensor shape `(1, 5, 224, 224)` and index counts `{0: 42986, 1: 1240, 2: 1630, 3: 1400, 4: 2920}`. The source-labelled second panel of `fetal_echo_image.jpeg` produced `(1, 5, 224, 224)`, resized to `(149, 143)`, with index counts `{0: 19949, 1: 187, 2: 423, 3: 338, 4: 410}`. These are unlabelled model outputs, not chamber areas or validated patient measurements. The author's test images contain no ground-truth masks and the code does not map numeric indices to chamber names. The paper names five classes but does not explicitly establish their numeric IDs; output channel 0 also covers most pixels, so its listed conceptual order cannot safely be treated as numeric indexing. The adapter deliberately has no clinical graph or review integration until the author supplies the class-index mapping or labelled ground truth.

Model startup: the live port 8002 process uses `backend/.venv/bin/python`, where `import torch` raises `ModuleNotFoundError`, and its visible environment does not configure the research manifests. The existing `backend/run-fetal-research.sh --noncommercial-research` uses the separate Python 3.11 environment and manifests; a startup notice now explains that stale analyses need rerunning. In that environment FOCUS ran on the test panel in the previous check, and FetalCLIP ran during this check (top similarities: aortic arch 0.214, five-chamber 0.206, four-chamber 0.200; these are unverified prompt similarities). Existing live services were not restarted.

Verification: focused backend tests passed 3/3 and frontend graphs passed 12/12; production build passed with the existing bundle warning. An initial backend test invocation accidentally combined Python 3.13 with the Python 3.11 package path and failed collection; the normal environment rerun passed. No clinical approval, named chamber measurements, expert review, or browser workflow is claimed.

Chamber-area comparison: `FetalContours` lets the user record systole or diastole with each manual chamber contour; `routes.py` stores the phase with the existing NumPy polygon-area result, and `FetalReview` preserves it during correction. `FetalScientificGraphs` groups values only when image, panel, frame, phase, method, units and review status match; it links to the contour tool. Uncalibrated screenshots produce unverified pixels², never mm². The frontend graph suite passed 12 tests, including separate synthetic LV/RV and LA/RA comparisons and different-panel isolation. Focused backend tests passed 4 tests, and the production build passed with its existing size warning. The new phase selection and complete annotation workflow have not been verified in the browser; existing patient records were not changed.

Cardiothoracic graph card: `FetalScientificGraphs` now offers explicit panel confirmation and calls the existing `segmentRegion` handler, displays FOCUS mask pixel counts and an unverified overlay, and explains missing or non-contained masks. `ScientificBarChart` no longer calls every displayed candidate saved. Existing NumPy mask counting remains unchanged. Browser on port 3000 displayed the new panel selection for the existing JPEG; no patient data was altered. Isolated frontend fixtures: 10 passed including non-contained masks; focused backend tests: 5 passed; production build passed with bundle warning. FOCUS inference on the actual image was separately run in the configured research Python environment in the prior check; the browser action has not been run against the current backend.

Latest integration: `workspaceService.fetalDataset` retrieves existing fetus-scoped measurement records; `FetalScientificAnalysis` loads them when an image is selected and refreshes after annotation saves or review updates. `FetalScientificGraphs` and `ScientificBarChart` display manually traced chamber areas in pixels² as unverified research candidates when calibration is missing. Physical dimensions still require calibrated DICOM. No values are manufactured. The live page at port 3000 displayed the source OCR axis and the new empty-state instructions, but the selected image had no saved contour results; no patient annotations were changed. Focused backend tests passed 5/5, graph tests passed 9/9 including pixel and FOCUS candidate fixtures, and the frontend build passed with its existing bundle warning. The live FOCUS inference and full annotation workflow remain unverified in the running backend.

FOCUS candidate integration: `FetalScientificAnalysis` passes a contained FOCUS mask ratio as an unverified research candidate; `FetalScientificGraphs` and `ScientificBarChart` display it with its segmentation overlay. NumPy counts mask pixels in the existing inference code. Direct inference on the source-labelled second panel of the existing JPEG using `/Users/user/echo-ai-models/focus-v2/manifest.json` produced 1035 cardiac pixels and 4236 thoracic pixels (24.43%); this has not been clinically reviewed. The model only supports cardiac and thoracic masks. An initial invocation without the configured Python package path failed with `ModuleNotFoundError: No module named 'torch'`; using the research script's PYTHONPATH succeeded. Focused backend tests: 5 passed; graph tests: 7 passed; build passed with bundle warning. Browser workflow and remaining annotation graphs were not verified in this run.

Follow-up: `FetalScientificGraphs` previously still required a saved ID, so calculated candidates were filtered out before reaching the chart. It now accepts calibrated candidates and uncalibrated same-image contour ratios, and separates approved from unverified records. `ScientificBarChart` uses the same eligibility rule. Seven existing graph tests and the production build passed; the running image #4 API returned nine panels and OCR 46.6° (15°–55°). This does not verify segmentation or the full requested annotation workflow.

Files: `frontend/src/components/FetalScientificAnalysis.jsx` and `frontend/src/components/ScientificBarChart.jsx`.

Code: Scientific Graphs now receives saved measurements plus newly calculated measurements in the current session, avoiding duplicate rows when a saved record is loaded. The chart accepts calibrated candidate measurements even before they have a saved measurement ID; its existing status label continues to identify these as unverified.

Why: Measurements should appear under their graph headings when calculated, instead of requiring CSV export or waiting for the reviewer history load. CSV remains an optional download.

Scientific method: No new NumPy or PyTorch calculation was added. The chart displays the existing calibrated annotation result and preserves its verification state.

Expected output: A valid calculated chamber area, dimension, valve diameter, vessel diameter or geometric angle appears in its matching graph beneath that heading. Missing or uncalibrated values remain excluded.

Test result: Seven graph fixture tests passed (`node --test tests/*.mjs`); production build passed with the existing large-bundle warning. Browser rendering of a newly calculated candidate beneath each heading has not yet been exercised after this change.

FOCUS public dataset comparison integration (30 November 2026):

- `backend/fetal_ai/focus_comparison.py` loads the supplied checkpoint once, runs the supplied preprocessing and network on the selected crop, and counts predicted pixels with `np.count_nonzero`. NumPy computes the histogram, mean and sample standard deviation from the supplied test-set CSV. It withholds a ratio when the masks fail geometry checks. This is research output, not a clinical reference.
- `backend/fetal_ai/routes.py` passes the selected panel coordinates to FOCUS and DPC, includes the FOCUS comparison in the analysis response, and retains panel identity. `backend/run-fetal-research.sh` configures the supplied Downloads folder when present.
- `frontend/src/components/FetalScientificGraphs.jsx` shows the crop, predicted overlay, counts, dataset histogram, metrics and verification warnings within the existing cardiothoracic card. `FetalScientificAnalysis.jsx` passes the current analysis to the graph and uses source labels where an unambiguous four-chamber panel is available.
- Live analysis of existing image 4, user-confirmed panel 2: 2,224 heart pixels, 11,187 thorax pixels; ratio withheld because the predicted thorax touches the panel edge. Dataset: 50 test images, mean 23.4079%, sample SD 3.3746 percentage points. Supplied held-out mean Dice: heart 0.7473, thorax 0.8292. DPC returned numbered regions without an established anatomical class mapping.
- Verification: 16 frontend tests passed, 8 focused backend integration tests passed with isolated MongoDB, and the production build passed with the existing bundle-size warning. A server-rendered check used the actual response. The interactive browser workflow was not verified because browser automation was unavailable. The running backend on port 8002 was restarted to load the new configuration.

## Latest verification supersedes earlier status notes (30 November 2026)

The current browser run did complete on port 3000 using image #4 and the explicitly confirmed Panel 2. The UI showed nine montage panels, OCR axis 46.6° with printed 15°–55°, actual FOCUS masks and histogram, the supplied model metrics, DPC numbered overlay, and both chamber comparison charts. FOCUS output was cardiac 2,224 pixels², thoracic 11,187 pixels², and 19.88% unverified candidate ratio; the thorax touches the crop edge, so the clipping warning remains. DPC output was LV 19,949, LA 187, RV 423, RA 338 pixels² based on the published provisional class order; these labels remain unverified and class 0's unusually large area needs reviewer correction/rejection before interpretation.

Current checks: backend focused tests 8/8; frontend graph tests 17/17; `npm run build` passed with the existing chunk-size warning. The first graph test run exposed two stale assertions/fixture omissions; those tests were corrected and the full graph suite then passed. Browser console contained only existing React Router future warnings.

The browser run verified segmentation display and graph population, not DPC reviewer submission, persistence after reviewer correction, or an end-to-end FOCUS review. No clinical validation is claimed. Earlier statements in this file that the browser workflow was not verified or that the page had no dynamic ratio/chamber graph results are superseded by this entry.

## Reviewer correction retrieval fix (30 November 2026)

`backend/fetal_ai/routes.py:get_analysis` now looks up the latest authenticated review for the exact mask, panel and fetus. For an identified mask, it restores the saved class-to-anatomy map and recomputes each class area from the persisted label map with `np.count_nonzero`. This fixes the refresh bug where the backend retained the review audit but returned the model's default class mapping. The review response also returns the image-specific mapping, counts, reviewer, timestamp and reason.

`FetalScientificGraphs.jsx` passes the saved review response to `FetalScientificAnalysis.jsx`; the analysis state updates immediately and refreshes the saved measurement dataset. Raw provisional DPC candidates are hidden after identification or rejection so saved, reviewer-labelled records drive the LV/RV and LA/RA graphs without duplicate model bars. The measurement status remains a research candidate; class identification is not clinical approval.

The integration test now identifies classes, retrieves the mapping and pixel counts through a fresh GET, corrects an assignment, retrieves the corrected result again, rejects the mask, and confirms fetus scoping. The first run exposed string class IDs during NumPy counting; converting IDs back to integers fixed it. Final tests: backend review/research suite `python -m pytest tests/test_fetal_persistence_integration.py tests/test_chamber_segmentation.py tests/test_fetal_research_tools.py -q` passed 10/10; frontend graph suite passed 17/17; production build passed with the existing large-chunk warning. The actual image browser run verifies inference display and graph values; reviewer correction on that live case was intentionally not submitted. Qualified clinical review and validation remain external requirements.

## Measurement pipeline quality and calibration correction (30 November 2026)

This entry supersedes earlier notes that treated DPC pixel counts as chamber area results or placed a FOCUS ratio on the graph despite a clipped thoracic mask.

### DPC-MSGATNet validation and class mapping

`backend/fetal_ai/chamber_segmentation.py` keeps the author model and checkpoint. The published paper describes its five output classes in order as LV, LA, RV, RA and Background. The official test code uses `gray=no`, 224×224 nearest-neighbour resizing, tensor conversion and per-channel normalization with mean and standard deviation 0.5; the adapter already used RGB and the mathematically equivalent [0, 255] to [-1, 1] transform. Its strict state-dict load succeeded, output is `(1, 5, 224, 224)`, and `argmax` returns the same winning channel as softmax followed by argmax.

`assess_prediction_quality(labels)` now blocks area and ratio outputs when any class is missing, a predicted anatomical class touches the panel border, or one chamber takes more than 80% of the panel. The 80% value is a conservative software sanity guard, not a medical threshold or a claim of validation. It caught the actual failure: Panel 2 gives class 0 93.63% of panel pixels. The author repository's five included test JPEGs also gave class 0 shares of 85.67%, 86.05%, 90.87%, 86.59% and 90.31%; all are withheld by this guard. The checkpoint runs, but its masks are not currently suitable as measurements. The public repository does not include paired labelled masks for these sample JPEGs, so sensitivity, Dice and IoU cannot be measured here. The paper reports class order, but local class-to-anatomy accuracy cannot be independently checked without those masks.

```python
dominant_fraction = float(fractions[:4].max())
if dominant_fraction > MAX_SINGLE_CHAMBER_FRACTION:
    flags.append("A predicted chamber exceeds the technical mask sanity limit.")
```

This uses NumPy to count class labels and express each class as a fraction of the source panel. Failed predictions remain available as an overlay and collapsed developer diagnostics; they do not create graph bars or reviewer measurement records. The API repeats the quality check when a reviewer tries to identify classes, and recomputes it for old cached masks.

### Calibration and supported measurements

`selected_frame_spacing(metadata, frame_bounds)` accepts DICOM spacing only if exactly one ultrasound spatial region covers the entire selected panel. `calibrated_class_areas(pixel_counts, spacing)` multiplies each original-coordinate mask count by the two millimetre-per-pixel spacings. This produces mm² only when calibration is finite, positive and panel-matched. The helper is not used for the supplied JPEG because it has no calibration.

`same_frame_area_ratios(anatomical_pixel_counts, quality_control)` uses NumPy `divide` to calculate LV/RV and LA/RA ratios only after mask QC passes and all four chambers have nonzero counts. It returns no ratios after failed QC. These are dimensionless same-frame values; they do not depend on pixel resolution. The frontend now reads these API calculations instead of dividing model counts in JavaScript.

```python
if not quality_control.get('measurements_eligible'):
    return None
ratios[name] = float(np.divide(values[0], values[1]))
```

The supplied FOCUS inference has 2,224 cardiac pixels and 11,187 thoracic pixels in its internal diagnostics. Its thoracic mask touches the panel border, so the image ratio is now `None` and the imported-image marker is not drawn. The FOCUS reference distribution remains visible because it is based on equivalent cardiothoracic ratios: 50 held-out records, mean 23.4079%, sample SD 3.3746 percentage points. The provided model metrics are displayed as source-reported metrics; they were not recalculated in this run.

### Frontend presentation

`FetalScientificAnalysis.jsx` puts mm² chamber areas, dimensionless ratios and other eligible measurements in the primary table. Raw `pixels²` rows are placed under a collapsed developer diagnostics section. `FetalScientificGraphs.jsx` does the same for DPC and FOCUS mask pixel counts, shows mask overlays, and suppresses the FOCUS candidate marker if clipping or containment checks fail. `ScientificBarChart.jsx` no longer renders raw pixel areas. LV/RV and LA/RA comparison cards accept calibrated mm² or QC-passed same-frame ratios, and reject rows with quality flags.

### Verification

- Exact `backend/uploads/fetal_echo_image.jpeg`: nine montage panels, source OCR 46.6° and printed 15°–55° interval. Panel 2 was selected from the user-confirmed four-chamber label and crop coordinates `[148, 0, 143, 149]`; this run's panel-label OCR returned no view label. Output tensor `(1, 5, 224, 224)`; class counts `{0: 19949, 1: 187, 2: 423, 3: 338, 4: 410}`; DPC measurement status: withheld (class 0 is 93.63%, and a predicted anatomical mask touches the crop boundary).
- The same panel resized 2× produced class fractions differing by at most 0.00108 (about 0.11 percentage points). This checks numerical stability of the model's image-size normalization, not segmentation correctness.
- FOCUS mask calculation tests: valid synthetic same-frame masks produced a 100/900 ratio and calibrated areas of 12.5 mm² and 112.5 mm²; an edge-clipped thorax withheld the ratio. These fixtures are isolated tests, not patient data.
- Backend calculation/calibration tests passed 17/17; authenticated persistence/review tests passed 2/2; frontend graph tests passed 18/18; `npm run build` passed with the existing bundle-size warning. The environment has no `pytest` module, so the Python tests were run with `unittest`. A test was initially stale about the class-order wording; it was updated and the graph suite passed.
- No browser run was performed in this task. The actual supplied image was tested through the local preprocessing, checkpoint and segmentation functions, not a live browser session.

Clinical validation is not complete. The official sample images are unlabelled, the 80% rule is an engineering guard only, the DPC output is rejected on those samples and the supplied panel, and no physical values are available for the uncalibrated JPEG. Do not treat these model predictions or FOCUS distributions as approved clinical measurements.

## Independent model validation and diagnostics consolidation (30 November 2026)

Added `backend/validate_fetal_models.py`. It uses the locally supplied FOCUS ZIP/checkpoint and the locally supplied DPC checkpoint and samples; it downloads and trains nothing. It writes per-image FOCUS composites, DPC test-sample tensor previews/masks/overlays, uploaded-image inputs/masks/overlays, technical QC and the complete JSON report to `~/echo-ai-models/model-validation/validation-report.json`.

FOCUS was run on all 50 held-out annotated images using both the supplied `echo_compare.py` inference and the app's text-suppressed input path. Official raw-input means were heart Dice 0.74664 / IoU 0.61277 and thorax Dice 0.82886 / IoU 0.72259. The app input path means were heart Dice 0.74703 / IoU 0.61314 and thorax Dice 0.82925 / IoU 0.72288. Official cardiothoracic-ratio absolute error was 5.161 percentage points (n=50); the app input path was 5.239 points (n=50). The masks differed by a mean 0.096% of heart pixels and 0.323% of thorax pixels across the held-out set, so the two FOCUS preprocessing paths are close on this test set.

On the supplied upload, montage detection selected source panel 2 at `[x=148, y=0, width=143, height=149]`. OCR margin suppression changed 1,690 pixels without changing crop coordinates. FOCUS raw-panel candidate ratio was 19.880%; the text-suppressed same-bounds candidate was 24.597%, a 4.717 percentage-point change. Both predictions touch the panel border, so the app correctly withholds either ratio. This quantifies the effect of preprocessing on this particular source; neither number is a valid clinical measurement.

DPC-MSGATNet loaded the local checkpoint strictly with output `(1, 5, 224, 224)`. The official repository specifies `gray=no`, 224-square nearest-neighbour resizing, RGB ToTensor and channel normalization with mean/SD 0.5, followed by softmax/argmax; Echo AI's logit argmax gives the same class map. The paper defines channels 0–4 as LV, LA, RV, RA and background, respectively. The author's local package has five RGB test JPEGs but no paired labelled masks. Therefore the numeric order and background index are documented, but per-image GT agreement and Dice/IoU cannot be validated on those five samples.

Under the official RGB transform, class 0 covered 85.60%, 85.91%, 90.86%, 86.53% and 90.21% of the respective author sample outputs. On the uploaded image, the official raw input assigned 19,954 of 21,307 restored panel pixels (93.65%) to class 0. The actual `segment_unlabelled()` backend path produced the same label map as the independent validation path after text suppression. Comparing official raw input with the app's cleaned input changed 0.591% of restored pixels. The excessive class-0 region is therefore not caused by the backend's resize, RGB normalization or argmax implementation. Since no author GT masks are available, the remaining cause cannot be distinguished between checkpoint quality/compatibility beyond state-dict shape and generalization to this image; no Dice/IoU or clinical performance claim is made.

The actual upload artifacts include the original Panel 2, text-suppressed same-bounds view, FOCUS and DPC model tensor previews, predicted masks and overlays. A separate anatomy crop was not guessed: the source does not provide a verified active-anatomy boundary, and cutting to an estimated boundary could remove anatomy. The same-bounds margin-text-suppressed input preserves all source coordinates.

`FetalScientificGraphs.jsx` now exposes FOCUS and DPC image/tensor/mask/overlay views and raw technical pixel counts inside one expandable “Model diagnostics” section. `FetalScientificAnalysis.jsx` no longer repeats the same raw pixel-count table under Scientific Measurements. The existing graphs, dataset comparison and clinician review paths were left intact; no new warning text or graph was added.

Verification: validation script `py_compile` passed; FOCUS run covered 50/50 masks and wrote 50 four-view composites; DPC inference ran on all 5/5 author samples and the uploaded image; the uploaded panel's actual backend and independent path labels matched after the same cleanup. Frontend tests passed 21/21. Production build passed; Vite reported the existing >500 kB bundle-size warning. No browser interaction was required for this independent model experiment. Clinical validation remains outstanding.

Author implementation sources consulted: [DPC-MSGATNet test.py](https://github.com/QiaoSiBo/DPC-MSGATNet/blob/main/test.py), [utils.py](https://github.com/QiaoSiBo/DPC-MSGATNet/blob/main/utils.py), [model paper](https://doi.org/10.1007/s40747-023-00968-x).

## Margin-text preprocessing retest (30 November 2026)

This entry supersedes the earlier text-cleanup counts above. The app now removes OCR-detected text only inside dark top/bottom panel margins, without cropping or resizing the source panel. `remove_margin_text` uses the local median of a surrounding ring as the replacement background. Low-confidence OCR regions are treated conservatively: bright tissue is preserved, and only bright character strokes over a dark background are suppressed. The original crop bounds are unchanged, so model masks remain aligned to source coordinates. The bright lower caption inside the scan is intentionally retained because suppressing it would erase ultrasound tissue.

```python
if confidence < 30:
    if float(np.mean(box > 72)) > 0.40:
        continue
    cleaned[top:bottom, left:right] = np.where(box > local + 30, local, box)
```

This uses NumPy array masks and local statistics to distinguish bright text strokes from broad bright image content. It addresses the confirmed source of the FOCUS/DPC input contamination: the full panel header was present in the selected crop. It does not alter either model's expected resize, normalization or output decoding.

`compare_panel` and `segment_unlabelled` both send this cleaned, same-coordinate crop into their existing model-specific transforms and return four visual diagnostics: original panel, preprocessed model input, predicted mask and overlay. The FOCUS transform still matches the supplied `echo_compare.py` transform when both are given the same cleaned crop: grayscale, aspect-preserving 128×128 letterbox and [0,1] values. DPC retains RGB, 224×224 nearest-neighbour resizing, per-channel [-1,1] scaling and `torch.inference_mode()` with output `argmax`.

The running frontend was retested on image #4 with Panel 2 selected. It displayed all four diagnostics for both models and reported six detected printed-label regions, 1,690 changed panel pixels, and preserved panel coordinates. The refreshed DPC result still failed the technical mask gates: class 0 covered 93.7% of the panel and a predicted anatomical mask touched the panel boundary. FOCUS also still had a mask touching the panel boundary. Therefore the cardiothoracic ratio and LV/RV and LA/RA comparisons remain withheld. This is the correct result for masks that fail geometric QC; no pixel counts are presented as clinical measurements.

The five author-provided DPC sample JPEGs were rerun with the final preprocessing and configured checkpoint. Each produced `(1, 5, 224, 224)`; class 0 fractions were 85.60%, 85.91%, 90.86%, 86.53% and 90.21%. All five failed the 80% technical sanity limit and touched the input boundary. No OCR margin pixels were changed on those individual sample images. The supplied sample package has no corresponding labelled segmentation masks, so Dice and IoU cannot be calculated. No accuracy score is inferred from the visual output. The class order described in the paper is retained as research metadata, not treated as proof that these predictions are anatomically correct.

Verification after the preprocessing change: focused backend tests passed 16/16 (`test_panel_text_preprocess`, FOCUS comparison/diagnostics, chamber QC and calibration); frontend graph tests passed 18/18; `npm run build` passed with the existing >500 kB chunk warning. The browser visibly showed the refreshed image and current QC messages. Clinical validation remains external and no clinical result is claimed.

## FOCUS higher-resolution training and held-out comparison (30 November 2026)

`backend/fetal_ai/train_focus.py` now supports 384-pixel input (with explicit supported-size choices), paired geometric and ultrasound-style augmentation, optional warm-start from an existing FOCUS checkpoint, and checkpoint provenance. Cardiac and thoracic masks receive the same geometric transform as the image; masks use nearest-neighbour interpolation so class labels are not blended. The existing `BCEWithLogitsLoss` plus soft Dice loss is retained to combine per-pixel classification with region overlap under class imbalance. A history plotting bug was fixed so list-valued Dice metrics are not treated as scalar losses.

```python
grid = F.affine_grid(theta, image.size(), align_corners=False)
image = F.grid_sample(image, grid, mode="bilinear", padding_mode="zeros", align_corners=False)
mask = F.grid_sample(mask, grid, mode="nearest", padding_mode="zeros", align_corners=False)
```

This applies one sampled affine transform to the image and paired masks. Bilinear interpolation suits image values; nearest-neighbour preserves discrete mask labels. The purpose is to expose the model to small scale and position changes without changing anatomical correspondence.

`backend/compare_focus_models.py` evaluates the author checkpoint, existing FOCUS v2 and the 384-pixel v3 checkpoint on the publisher's fixed validation and held-out test splits. It reports per-image Dice/IoU and cardiothoracic ratio absolute error, using the app's existing mask QC to separately report ratio errors only when both predicted masks pass. No frontend, graphs or quality checks were modified.

On the independent 50-image test split, the author checkpoint scored heart Dice 0.74664 / IoU 0.61277 and thorax Dice 0.82886 / IoU 0.72259; CTR ratio MAE was 5.1612 percentage points. Existing v2 scored 0.89094 / 0.80783 for heart, 0.93485 / 0.88150 for thorax, and 2.2862 percentage points ratio MAE. V3 scored 0.90954 / 0.83627 for heart, 0.94093 / 0.89042 for thorax, and 2.5042 percentage points ratio MAE. Paired bootstrap intervals for v2→v3 were +0.01861 heart Dice [0.00873, 0.03003], +0.02844 heart IoU [0.01329, 0.04572], +0.00607 thorax Dice [-0.00242, 0.01766], +0.00892 thorax IoU [-0.00383, 0.02599], and +0.2181 percentage points CTR MAE [-0.3156, 0.7609]. V3 improves heart segmentation on this test split; the CTR error difference is not conclusive. V3 is selected in `backend/run-fetal-research.sh` as the research FOCUS checkpoint. This is a held-out research comparison, not clinical validation.

On the exact uploaded JPEG, configured app inference produced 2,439 cardiac and 7,436 thoracic pixels, ratio 32.7999% (pixel-area ratio); existing technical QC passed. These are unverified research candidates from an uncalibrated still image, not physical areas or approved clinical results. The upload has no ground-truth segmentation, so its accuracy cannot be computed.

The FOCUS source archive is locally available and its public record states CC-BY-4.0. FH-3K material was investigated, but the official release has no verifiable dataset license, so it was not used for training. FETUS 2026 baseline code is MIT-licensed; that does not license its separately hosted challenge data. Its public code documents mask IDs but does not map them to LV/RV/LA/RA, and no authorized local challenge data was available. Therefore no chamber-specific model was trained or integrated, and no chamber identity was guessed.

Verification: training completed for the 384-pixel FOCUS candidate and its saved history and metrics were evaluated on the official 50-image test split. Focused backend `unittest` tests passed 3/3; Python compilation and `sh -n backend/run-fetal-research.sh` passed. The research backend was restarted with the v3 manifest and listens on `127.0.0.1:8002`; `/openapi.json` returned HTTP 200. The frontend, graphs and existing QC were not changed. External clinical validation and an authorized, chamber-labelled dataset remain outstanding.

### Chamber-training dataset access audit follow-up (30 November 2026)

A second local search of `Downloads`, `echo-ai-models` and this workspace found no FH-3K files, FETUS HDF5 images/labels or verified LV/RV/LA/RA training masks. The only labeled fetal ultrasound dataset present locally is FOCUS, whose masks label the heart and thorax only; it cannot supervise four separate chambers.

The official FETUS challenge site describes 13 anatomical segmentations and 11 biometric parameters and says post-challenge data sharing is planned. The public baseline specifies 512×512 RGB HDF5 images, view IDs, and masks with integer IDs 0–14, but the available baseline documentation does not identify those IDs by chamber. Its MIT license covers the baseline code; it does not establish a license or access grant for the separately provided clinical dataset. No challenge archive is present locally.

FH-3K is reported as 3,360 images across five planes, with a public subset of 50 images and annotation files per plane. The official release page does not provide a dataset license, so the subset was not used. FeEcho4D is an additional possible research source, but its published annotations are for LV cavity and myocardium on radial 4D slices (LV label 127, MYO label 255), not matched LV/RV/LA/RA masks on four-chamber still images. Its site states non-commercial research use. It cannot validly fill the missing chamber labels for this task.

This audit leaves a concrete blocker for chamber model training and independent evaluation: an authorized dataset archive plus a verified mapping from each mask ID to LV, RV, LA and RA, with patient identifiers for a leakage-safe split. Until those are available, creating a trained chamber model, reporting per-class Dice/IoU or chamber-ratio error, or replacing DPC-MSGATNet would require invented labels or unsupported evaluation. No such model was trained, and no chamber model was integrated. Existing FOCUS training and its measured held-out improvement remain complete.

## Reproducible five-class chamber annotation and training pipeline (30 November 2026)

This milestone implements the software needed to collect reviewed four-chamber masks and later train/evaluate a five-class U-Net. It does not create or infer expert labels. FOCUS v2/v3 checkpoints and their previous reports were left in place.

### Annotation and training data

`backend/fetal_ai/chamber_annotations.py` fixes the new mask schema as background 0, LV 1, RV 2, LA 3, RA 4. Named image-coordinate contours are rasterized with NumPy/Pillow; invalid geometry, edge-clipped contours, and overlapping regions are rejected. Exported masks retain a source image reference and class-map version. A FOCUS training annotation is accepted only when its source image bytes exactly match an image inside the locally configured CC BY 4.0 dataset archive.

```python
labels = rasterize_chamber_contours(contours, source_shape, panel_bounds)
verify_focus_source(archive_path, source_image_path, source_pixels)
```

The rasterizer turns reviewed polygons into integer pixel labels, and the source check prevents a similarly named or altered image from being attributed to FOCUS. NumPy arrays keep contours and masks in source-image coordinates. This supports supervised learning without treating unreviewed model output as ground truth. Synthetic tests use explicitly synthetic polygons only.

`backend/fetal_ai/chamber_training.py` provides `ChamberMaskDataset`, paired aspect-preserving image/mask preprocessing, paired geometric and ultrasound-style augmentation, patient-level split validation, cross-entropy plus multiclass Dice loss, and NumPy confusion-matrix/Dice/IoU calculations. Horizontal flips also swap left/right labels. Dataset manifests reject non-FOCUS licensing, unknown mappings, missing patient IDs and non-approved masks.

```python
probabilities = logits.softmax(dim=1)
targets = F.one_hot(masks.long(), num_classes=5).permute(0, 3, 1, 2)
loss = F.cross_entropy(logits, masks.long()) + multiclass_dice_loss(logits, masks)
```

The softmax and one-hot target let the loss compare five mutually exclusive classes at each pixel. The patient splitter keeps all frames from the same reviewed patient in one partition, which reduces train/test leakage. A 384-pixel default input preserves aspect ratio with letterboxing; the dataset class accepts larger supported sizes when memory allows.

### Training, evaluation, and inference safety

`backend/fetal_ai/train_chambers.py` trains the existing small U-Net implementation with a seeded PyTorch `DataLoader`, saves the best validation checkpoint, training loss plot, patient split file, class mapping and SHA-256 manifest. It always starts with `inference_enabled: false`.

`backend/fetal_ai/evaluate_chambers.py` evaluates only a recorded patient split, saves per-class metrics, confusion matrices and source/mask/prediction overlays, and can compare against the existing DPC research model. The gate permits research inference only after an independent held-out test has at least ten patient groups, the paired-bootstrap lower confidence bound for mean Dice improvement is above zero, and no foreground class falls more than one Dice point behind the baseline. This is a technical deployment gate, not a clinical-accuracy threshold.

```python
report["inference_eligible"] = bool(
    args.split == "test"
    and comparison["patient_count"] >= 10
    and comparison["ci_95_percent"][0] > 0
    and all_classes_non_degraded
)
```

The evaluation report path saved in the model manifest is relative to the manifest file's directory. This matters when metrics are written to a separate output folder; previously the inference loader could not find such a report and safely refused an otherwise valid manifest. The integration test now trains one CPU epoch on an isolated synthetic fixture, evaluates its held-out split, and checks that the recorded report resolves. Its scores are software-test artifacts, not model-performance results.

`backend/fetal_ai/chamber_segmentation.py` adds a separate loader for the five-class checkpoint. It checks checkpoint hash, class-map provenance and the signed-off independent evaluation report before inference. Its U-Net QC treats class 0 as background; the existing DPC class policy remains separate and unchanged. NumPy computes same-frame ratios only after mask checks, and physical areas are returned only with valid pixel spacing.

```python
if manifest.get("inference_enabled") is not True or evaluation.get("eligible") is not True:
    raise ValueError("Chamber checkpoint is disabled until independent test evaluation passes")
model.load_state_dict(weights, strict=True)
```

The loader refuses absent or stale files instead of quietly substituting random weights. PyTorch `inference_mode()` is used for prediction to avoid storing gradients during evaluation.

`backend/fetal_ai/routes.py` dispatches to this model only when its manifest is explicitly configured, chooses the correct model-specific reviewer mapping rules, and allows only exact-source FOCUS masks into the CC BY training export. `backend/run-fetal-research.sh` points the annotation/export pathway at the existing local FOCUS archive without changing either installed FOCUS checkpoint.

```python
if trained_manifest:
    result = segment_reviewed_chambers(frame, trained_manifest, spacing_xy)
```

The route passes the selected panel pixels and calibration to the gated model adapter. The startup script exposes the local FOCUS archive path; it does not download or retrain anything.

### Frontend workflow

`frontend/src/components/FetalContours.jsx` supports named chamber contour editing, retrieval and authenticated review through the existing annotation API. `frontend/src/services/workspaceService.js` exposes those existing route calls to the component. `frontend/src/components/FetalScientificAnalysis.jsx` sends eligible chamber candidates to the existing measurement rows/graphs without promoting them to approved clinical values. `FetalScientificGraphs.jsx` displays model source/review status and locks class assignment when mapping is independently verified. `ScientificBarChart.jsx` rescales dimensionless ratios for visibility while preserving their actual ratio values. No new graph or review system was added.

```jsx
const result = await workspaceService.saveChamberAnnotation(image.id, {
  region_id: panel?.id,
  anatomical_view: 'Four-chamber view',
  contours: namedContours,
  source_dataset: 'FOCUS',
  source_license: 'CC-BY-4.0',
  source_image_id,
  supersedes: currentAnnotation?.annotation_id || null,
}, token)
```

The editor sends named contours with the selected panel and source record to the authenticated API. The backend returns a pending annotation; only the existing reviewer action can approve it for training export. `FetalScientificAnalysis` attaches the segmentation overlay and unverified status to eligible calculated candidates, while the existing graphs consume those candidate records.

### Testing and remaining data dependency

`backend/tests/test_chamber_training_pipeline.py` covers contour rasterization/rejection, exact FOCUS source matching, approved-manifest checks, dataset pairing, DataLoader shapes, patient isolation, finite loss/gradients, resize restoration, metrics, inference gating, training-loss plotting, overlay output, and a one-epoch synthetic train-to-held-out-evaluate integration. `backend/tests/test_fetal_persistence_integration.py` covers the authenticated persistence/review/export path and confirms selected-panel coordinates reach the five-class adapter. `frontend/tests/fetal-scientific-graphs.mjs` checks candidate eligibility and existing graph rendering.

Actual verification on 30 November 2026: backend `unittest discover` passed 47/47, including the isolated CPU train/evaluate integration; frontend graph tests passed 19/19; `npm run build` passed with the existing Vite warning that the minified JavaScript chunk exceeds 500 kB; Python compilation passed. The UI controls were inspected in the running browser, but a complete contour-save-and-refresh browser workflow was not executed against an isolated browser record. API persistence/review/export was exercised using isolated synthetic test records.

No chamber model was trained because the local FOCUS masks identify only heart and thorax, not the four chambers. FH-3K's paper reports a public subset of 50 annotated images per each of five planes, but the author release page does not provide a verifiable dataset license; it was not used. The [official FETUS 2026 baseline](https://github.com/Cola-shao/FETUS-Challenge-ISBI2026) is MIT-licensed code with HDF5 images and integer segmentation masks, but its README says the dataset is separately provided by organizers and the baseline’s view-specific class IDs do not establish a verified LV/RV/LA/RA map. The data require organizer access; no local authorized archive or patient identifiers were found. Therefore no four-chamber class metrics or new inference checkpoint are claimed. Existing FOCUS v3 heart/thorax held-out performance is documented above and remains separate from this chamber pipeline.

## Five anatomical measurement cards

- `measurements.py` and `routes.py` use `np.linalg.norm(points[1] - points[0])` for research pixel distances. With valid DICOM spacing, the coordinate differences are scaled in each direction before measuring. The landmark route checks image bounds, view and calibration.
- `routes.py` calculates LV/RV and LA/RA from two positive polygon areas on a single panel. `save_measurement_batch(item, rows, authorization)` writes both areas and the ratio together under the current fetus assignment. The dataset retains the research flag so saved pixel measurements can render after reload.
- `workspaceService.js` sends both contours to the paired endpoint. `FetalContours.jsx` reuses the existing drawing controls, and edits invalidate the old calculation. `FetalLandmarks.jsx` draws the selected endpoints and measurement line for dimensions, valves and vessels.
- `FetalScientificAnalysis.jsx` gates automated chamber candidates on mask quality and mapping. `FetalScientificGraphs.jsx` and `ScientificBarChart.jsx` reuse the existing charts with the source panel and explicit research units. FOCUS adds `np.percentile(values, [0, 25, 50, 75, 100])` for a median and box plot using the same cohort as its histogram.
- Backend 49/49, frontend graph tests 22/22, production build passed with the existing bundle size warning. Model training tests use synthetic fixtures. The running API returned nine panels for image 4 and withheld its chamber ratios because class 0 covered 95.8% and a mask touched the panel edge. Full browser annotation and persistence were not verified here. No clinical validation or new automatic landmark model is claimed.

## Live FOCUS v3 routing correction

- `routes.py` now calls `focus_segmentation(frame)` for model inference and uses `focus_reference(bundle)` only for public cohort statistics. Previously the comparison bundle redirected the entire request to its own 128-pixel model. Calibration requires a mask pair that passes QC.
- `inference.py` uses the manifest content hash and `FOCUS_PREPROCESS_VERSION` as the cache key. The loader verifies the checkpoint checksum before loading weights and exposes the actual input tensor shape. `focus_metrics(path, spec)` checks the evaluation file's checksum and resolution against the manifest before reporting metrics. Tests used the existing research Python environment.
- `focus_comparison.py` extracts the existing NumPy cohort summary into `focus_reference`, letting the 384-pixel model use the same public distribution independently of the legacy inference implementation.
- `FetalScientificAnalysis.jsx` reruns outdated FOCUS analysis on the previously selected panel. The browser audit used port 3001 with an isolated copy of the database on 8003.
- Live browser, Panel 2 of fetal_echo_image.jpeg. Input 384×384, 2,439 heart pixels and 7,436 thorax pixels. Evaluation showed Dice 0.910 and 0.941 and ratio MAE 2.50 percentage points across 50 images. DPC still failed quality checks. All seven graph headings were visible.

## Landmark heatmap training component

`backend/fetal_ai/landmark_training.py` adds `LandmarkDataset` and a small PyTorch U-Net heatmap trainer. It maps reviewed source-image coordinates into an aspect-preserving canvas and uses NumPy Gaussian targets. The named channels can represent ventricular, valve or vessel endpoints. Patient groups are separated using the existing split helper. Missing points do not contribute to the mean squared error. Every manifest entry must have an approved review, and the saved research checkpoint has inference disabled. A three-patient synthetic fixture ran one CPU epoch successfully. Evaluation, expert-label export and inference integration still need implementation before this is a complete pipeline.

`backend/fetal_ai/inference.py` now includes the actual checkpoint SHA-256 in the FOCUS cache key and rejects a key when the checkpoint differs from its manifest. This prevents an old inference cache from being reused if the weights file changes. The live API reported the existing 384×384 v3 output before this change. Focused backend tests passed 6/6 and graph rendering tests passed 22/22. The running backend needs a restart to pick up this cache change.

`backend/fetal_ai/evaluate_landmarks.py` evaluates the stored held-out patient split with PyTorch inference and NumPy Euclidean distance in source-image pixels. It removes letterbox padding before mapping predictions back to source coordinates. A temporary three-patient synthetic fixture completed training and evaluation with one held-out patient and one observation per synthetic landmark. The numerical errors are software-fixture outputs, not model validation. The evaluator does not enable inference. Reviewed landmark export, a validated inference adapter, and browser persistence checks remain open.

The existing Cardiologist review component can export approved landmark labels using its review credential. The endpoint keeps only current, approved calibrated manual distances with a supported view. It orders endpoints by image coordinate and uses view and measurement names as heatmap channel identifiers. The export records a patient group for split isolation. It includes coordinates and a local image reference. Preparing the matching authorised images and combining exports into a training manifest are separate steps. An isolated fixture kept the current approved record and excluded rejected and superseded records. Seven focused backend tests passed.


## 2026-11-30 Engineering Fixes

1. **Panel-cropped landmark inference (`backend/fetal_ai/routes.py`)**: `predict_landmarks` crops `pixels[top:top+height, left:left+width]` for the selected `region_id` panel before calling `predict_endpoints` and restores predicted coordinates by adding `(left, top)`.
2. **Strengthened landmark evaluation gates (`backend/fetal_ai/evaluate_landmarks.py`, `backend/fetal_ai/landmark_inference.py`)**: `evaluate_landmarks.py` computes and stores `dataset_sha256`; `landmark_inference.py` enforces `patient_count >= max(5, min_patients)`, verified `dataset_sha256` provenance, per-landmark `count >= min_landmark_count`, and `mean_error <= max_mean_error`.
3. **Manual-only landmark training exports (`backend/fetal_ai/routes.py`)**: `export_landmark_labels` filters out uncorrected model predictions (`model_version`, `checkpoint_sha256`, `research_candidate`, `Model-generated candidate`, or non-manual `source`).
4. **Save exact reviewed landmark prediction (`backend/fetal_ai/routes.py`, `frontend/src/components/FetalLandmarks.jsx`)**: `saveEvidence()` passes `model_version` and `checkpoint_sha256` to `measureFetalLandmarks` instead of rerunning `predict(true)`.
5. **Independent DPC class mapping verification (`backend/fetal_ai/evaluate_chambers.py`)**: Added `verify_dpc_class_mapping` and `--dpc-mapping-manifest` to require `verified_by`, matching `checkpoint_sha256`, and explicit `0..4` channel mapping before using a DPC checkpoint as a baseline.
6. **Reusable dataset comparison interface (`backend/fetal_ai/dataset_comparison.py`, `backend/tests/test_dataset_comparison.py`)**: Implemented `compare_datasets` for `chamber_ratios`, `ventricular_dimensions`, `valve_diameters`, and `vessel_diameters`; `pytest` passed 2/2 tests.
7. **Browser verification (7 graphs & FOCUS v3)**: Blocked on Chrome DevTools MCP (`DevToolsActivePort` not found).

## 2026-11-30 Pair-specific chamber overlays and panel state

### `backend/fetal_ai/chamber_segmentation.py` — `chamber_pair_overlay`

```python
pair_names = {
    'ventricular-area': ('Left ventricle', 'Right ventricle'),
    'atrial-area': ('Left atrium', 'Right atrium'),
}.get(pair)
wanted = {index for index, name in index_to_name.items() if name in pair_names}
for index in wanted:
    mask = label_map == index
    color = np.asarray(colors[index_to_name[index]], dtype=np.float32)
    image[mask] = (image[mask].astype(np.float32) * .45 + color * .55).astype(np.uint8)
```

The helper uses the mapping attached to the current model result, then changes only the two requested chamber classes. All other pixels, including background, stay as in the source panel. This avoids assuming one class order for DPC-MSGATNet and another for the reviewed five-class U-Net. NumPy boolean indexing selects the matching pixels.

### `backend/fetal_ai/routes.py` — `analyse`, `get_analysis`, `review_chamber_classes`

```python
if quality_control['measurements_eligible'] and mapping_is_confirmed:
    pair_overlays = {
        pair: chamber_pair_overlay(source_panel, labels, class_map, pair)
        for pair in ('ventricular-area', 'atrial-area')
    }
else:
    pair_overlays = {}
```

Analysis only generates the paired views after technical mask checks and mapping confirmation. The review and retrieval routes rebuild counts, ratios, calibrated areas and both overlays from the saved label map and the exact source-panel crop; rejecting a mask removes the overlays and measurement candidates. This keeps a reviewed class correction consistent after page refresh. NumPy `count_nonzero` and per-class equality masks derive results from the same segmentation array. The existing 80% dominance and boundary checks were not changed.

### `frontend/src/components/FetalScientificAnalysis.jsx` — `segmentRegion` and chamber candidates

```jsx
setPanelId(String(region.id))
setPanelViews((current) => ({ ...current, [region.id]: 'Four-chamber view' }))
setMeasurements([])
setContourResult(null)
```

Explicitly confirming a four-chamber region now selects that panel for the existing annotation controls and clears old results. A request counter and image identity check discard responses that arrive after the user changes image or panel. Automatic chamber candidates also require the current image and region, passed quality checks and a confirmed anatomical mapping, and each candidate receives its own pair overlay.

### `frontend/src/components/FetalScientificGraphs.jsx` — LV/RV and LA/RA cards

```jsx
const overlay = chamberSegmentation?.pair_overlays?.[definition.id]
```

Each card displays its matching overlay only when the saved segmentation belongs to the selected image and panel, passes technical checks, and has a confirmed non-rejected map. It no longer reuses the complete five-class overlay in both cards. Existing paired contour controls remain immediately available for a confirmed four-chamber panel.

### Verification

- `test_chamber_segmentation.py`: **8/8 passed**. Covers both model-specific channel maps, pair separation, unchanged background, invalid shapes, the existing quality gate, calibration and ratios.
- `test_fetal_persistence_integration.py`: **4/4 passed**. Covers inference context, authenticated class mapping/correction, rejected-mask withholding, recomputation after retrieval, and paired measurement persistence.
- Frontend test suite (`node --test tests/*.js tests/*.mjs`): **26/26 passed**. Includes pair-specific overlays and stale image/panel rejection.
- `npm run build`: **passed**. Existing Vite warning remains for the 1.10 MB minified JS bundle.
- Live browser check, `http://localhost:3000/images#measure-panel`, patient `PAT1001234`, image `fetal_echo_image.jpeg` (#4), Panel 2: selected and explicitly confirmed as a single four-chamber panel; inference returned; both cards used Panel 2 and both paired annotation tools were visible. The actual DPC mask was withheld: class 0 covered **93.7%** of the panel and a predicted mask touched the panel edge. No LV/RV or LA/RA model measurement or overlay was shown for this JPEG. The browser displayed the failure evidence rather than bypassing QC.
- Browser contour drawing/saving on this JPEG was not performed because that would create unverified patient annotations. The isolated API tests verify saved paired contours and retrieval; the live page confirmed the tools are available. No clinical validation is claimed.

## Automatic analysis integration follow-up

- `montage.py`, `analyse_montage` and `supported_landmarks`: each OCR-labelled panel now returns `supported_landmarks(matched)`, using the same view definitions imported by the API. An uncertain panel returns no automatically routed landmarks. This is eligibility metadata and does not establish anatomical correctness.
- `routes.py`, `export_landmark_labels` and `export_landmark_archive`: approved panel labels use `[[px - x, py - y] for px, py in ordered]`, and the ZIP writes `pixels[y:y + height, x:x + width]` to the corresponding panel filename. Translating coordinates and slicing the NumPy array keeps the training labels aligned with the cropped ultrasound. Whole-image labels retain the original coordinate system and patient grouping. Three existing landmark pipeline tests passed in the PyTorch environment. A focused test for a nonzero-offset export remains outstanding.
- `FetalScientificAnalysis.jsx`, chamber candidates: the ratio records are appended independently of the area unit selection, so valid calibrated areas and same-mask dimensionless ratios coexist. The frontend suite passed 26/26 and the production build passed with existing size and Browserslist warnings.
- Earlier browser verification in this workspace showed that the JPEG's Panel 2 DPC prediction failed the technical gate with 93.7% class-0 coverage and a boundary-touching mask. No fresh browser or calibrated acquisition run was completed in this pass. Checkpoint mapping verification on genuine labelled data, automatic landmark orchestration, geometric axis model support and clinical validation remain open.

## Persisted panels and automatic model routing

- `routes.py`: prediction and training export read persisted analysis with `response(conn, item)`. Prediction slices the selected source panel, checks local bounds, restores original coordinates, and uses the same calculation and calibration checks as manual landmarks. The regression uses real SQLite persistence, a nonzero crop, a stub prediction, and anisotropic calibration. It checks the physical distance and the local coordinates in the export archive.
- `routes.py` and `montage.py`: analysis routes supported landmark names by the source-labelled view or an explicitly confirmed four-chamber panel. A unique source-labelled four-chamber panel also allows FOCUS and chamber inference on that request. Uncertain panels require confirmation. Eligible landmark values are stored in the analysis as unverified candidates.
- `landmark_inference.py` and `evaluate_landmarks.py`: cache the loaded PyTorch model by checkpoint hash and reuse its heatmaps within the request. Three named points can represent vertex, cardiac direction and reference for a calibrated unsigned angle. The evaluator reports endpoint error and per-measurement MAE using NumPy distances and existing angle math. Runtime requires matching held-out physical-unit MAE and a documented manifest threshold for each measurement. The existing training loader already supports named heatmaps.
- `chamber_segmentation.py` and `routes.py`: an optional DPC mapping manifest must match the checkpoint SHA-256, document labelled evidence and map each class exactly once. Boolean indexing emits separate masks, counts and pair overlays after technical checks. The dominant-foreground and boundary checks use the verified background index while retaining the 80% cutoff. No verified manifest was available to enable on the local checkpoint.
- `dataset_comparison.py`: requires matching unit, cardiac phase, gestational context, measurement definition, calibration context, provenance and view. Different contexts form separate comparison groups. Single observations have no sample SD. API names are used where the definitions match.
- `FetalScientificAnalysis.jsx` and `FetalScientificGraphs.jsx`: persisted automatic candidates feed the existing scientific table and graphs. Predicted lines use the source crop and preserve provenance. The graph avoids repeating the same pair overlay. Existing review and manual tools remain available.
- Local JPEG through the Python inference path: nine panels detected; OCR read 46.6° and did not identify Panel 2 as four-chamber. Running the known sample Panel 2 explicitly produced a 32.80% FOCUS v3 research ratio and rejected DPC because class 0 covered 93.7% and the mask reached an edge. The archived author-sample run shows matching backend/original argmax on identical tensors, including class-0 dominance, and has no paired ground-truth masks. Genuine DPC mapping verification, evaluated landmark checkpoints, and clinical validation remain external dependencies. Physical measurements were exercised with a calibrated software fixture. A real calibrated scan and a fresh browser pass were not run.
- Frontend tests passed 26/26 and the production build passed with existing bundle-size and browser-data notices.
- Full backend unittest discovery passed 58/58, including persisted offset, calibrated distance, chamber quality and dataset context tests.

## Chamber evidence and browser follow-up

- Added a regression for automatic routing of a uniquely source-labelled four-chamber panel. The original explicit-confirmation test still runs. Backend 59/59 and frontend 26/26 passed.
- Panel 2's small bright caption is printed over bright ultrasound texture. Tesseract recovered the separate dark-background cardiac-axis header but no four-chamber phrase from this crop. Binarisation, sharpening, inversion, and tighter caption cropping did not provide a reliable label. The JPEG still requires explicit view confirmation.
- Reran the uploaded JPEG in the local browser with the existing FOCUS v3 and DPC checkpoints. All seven cards rendered. The browser reported 46.60° source OCR and 32.80% FOCUS research ratio. DPC's 93.7% class-0 output and boundary contact continued to withhold the chamber values. The JPEG carries no spatial calibration, and the dimensional cards retained manual tools.
- Audited the local DPC validation report and available training archives. The author sample archive contains images without paired masks. FOCUS contains ellipse, mask and rectangle annotations but no verified four-chamber class masks or named landmarks for the requested calipers. No reviewed landmark or chamber training manifest was found in the local model and FOCUS bundle directories. Neither pipeline was trained without a suitable labelled dataset.

## Follow-up on remaining evidence

- The official DPC-MSGATNet repository offers example images and the checkpoint while describing the full fetal dataset as forthcoming. The published paper describes an annotated study cohort, which does not establish a paired local validation release. DPC still requires actual paired expert masks and checkpoint-specific class verification before the existing evaluation and measurement gates can be satisfied.
- FETUS 2026 is a candidate for independent training or evaluation. The organiser describes multi-view segmentation and biometrics, and the official baseline expects a separate HDF5 image/label download. Before using it, obtain the authorised data package and confirm the class dictionary, patient grouping, named landmark coordinates, calibration, and permitted uses. A mask label or a scalar biometric alone is insufficient to train the current landmark heatmaps.
- Tested Vision OCR locally on the original montage, the extracted Panel 2, and enlarged caption crops. It recognised the separate cardiac-axis header but supplied no usable four-chamber caption. Existing explicit confirmation remains the route for this JPEG. A higher-resolution source or authorised view label is needed for reliable automatic routing of this panel. No application code or model weights changed in this follow-up.

## FCU-data, GRIT-OBB and confirmed panel persistence

- `backend/fetal_ai/routes.py` (`analyse`): stores `montage['confirmed_four_chamber'] = {'region_id': region_id, 'bounds': selected_region['bounds'], 'source': 'manual confirmation'}`. A new analysis prefers that confirmation only when the detected ID and bounds still match. This prevents an OCR miss from undoing the user's choice and avoids applying a stale label to a different crop. The same NumPy panel slice and existing PyTorch inference are used.
- `frontend/src/components/FetalScientificAnalysis.jsx` (analysis load): `montage?.confirmed_four_chamber || montage?.chamber_segmentation` restores the explicitly confirmed panel independently of model availability. The confirmation is view selection metadata and does not verify any measurement.
- `backend/tests/test_fetal_persistence_integration.py`: asserts the manual record is emitted only on explicit confirmation. Backend 59/59, frontend 26/26 and production build passed. In the live browser I confirmed Panel 2 on the supplied JPEG, received the 32.80% FOCUS research result, and refreshed and reopened the image. Panel 2 returned in both chamber cards. GET analysis returned the persisted manual marker and original bounds. All seven cards rendered. Manual contour and landmark persistence remains covered by regression tests. I did not save or approve test annotations in the browser against this record.
- FCU-data: local ZIP matched the official MD5. The archive has 150 JPEGs across 30 sample folders with five numbered files apiece. Visual spot checks found differing rendering and scanner overlays. No authoritative filename-to-view key or independently confirmed patient grouping was included. ResNet18 training, held-out metrics and inference integration are pending those labels and group definitions. Source: https://zenodo.org/records/18757737
- GRIT-OBB: the repository distributes model code but excludes trained checkpoints and datasets. The paper says additional annotations may be available on request. Their oriented boxes localise structures and cannot provide segmentation area or measurement endpoints. Sources: https://github.com/bill1034/GRIT-OBB and https://www.mdpi.com/2306-5354/13/11/1301

## Standalone FCU view annotation and training

`backend/fetal_ai/fcu_views.py` adds three standalone commands. It does not load the application or access clinical records.

- **`prepare`** uses the archive numbering as display order and writes each row with a blank patient, view and reviewer:

  ```python
  rows.append(dict(zip(FIELDS, (relative.as_posix(), sample, '', '', '', 'unverified'))))
  figure.savefig(root / 'contact_sheets' / f'{sample}.png', dpi=150)
  ```

  This produces five original images per Matplotlib sheet and leaves the scientific labels for a reviewer. The generated workspace was checked with Pandas: 150 unique images, 30 sheets, five images per sample, and every review field initially blank.

- **`review` and `verified_rows`** provide a terminal interface alongside each contact sheet. The reviewer enters a pseudonymous patient ID confirmed independently of the sample folder, chooses a view for each image, and types `VERIFY` to save. Blank skips the image and `x` clears assignments. CSV replacement is atomic. The training reader rejects a verified entry if its patient, reviewer, view or file is missing, or if verified rows disagree about the patient for a sample. The interface records a reviewer's attestation. It does not authenticate the reviewer or acquire patient identity from the archive.

- **`make_splits`, `build_model`, `train` and `summarize`** reuse `split_by_patient(rows, seed=seed)` and require verified examples of each of the five views in each split. ResNet18 uses `nn.Linear(model.fc.in_features, len(VIEWS))`, optionally starting from torchvision ImageNet weights. The validation macro recall selects one checkpoint, then the held-out test produces a five-class confusion matrix and per-class precision, recall, F1 and support. NumPy `np.add.at(matrix, (labels.numpy(), predicted), 1)` counts actual/predicted class pairs. The split manifest and evaluation are written alongside the weights.

`backend/tests/test_fcu_views.py` passed five focused tests in the existing PyTorch environment. It checks blank-manifest rejection, rejection of a review without patient grouping, rejection of a manually marked but incomplete verified row, no accuracy when there are no observations, and a five-logit forward pass with a tensor of zeros. The actual manifest was also passed to the training CLI to verify it refuses to start. No anatomical label, checkpoint, or performance score was created.

Local output: `~/echo-ai-models/fcu-view-annotation/`. Dataset credit: Benshuang Chen, FCU-data (v1), Zenodo, DOI 10.5281/zenodo.18757737, CC BY 4.0. Contact sheets render the source JPEGs with numbered captions. Keep the original images and pseudonymous grouping information local to the authorised review workspace.

## Research evaluation dashboard and anatomical classifier gates

| File and function | Code and reason | Expected output and verification |
| --- | --- | --- |
| `backend/fetal_ai/routes.py`, `research_model_evaluation`; `backend/fetal_ai/research_status.py`, `model_evaluation` | `GET /api/fetal-ai/research/model-evaluation` reads the two fixed bundled JSON reports and derives local configuration status from the five model manifests. It checks whether checkpoint files exist and uses the existing FOCUS evaluation metadata check. Paths and private training records are not returned. | The local endpoint returned HTTP 200 with both reports. FOCUS returned matching held-out evaluation metadata after the status check was updated. |
| `frontend/src/components/FetalModelEvaluation.jsx`, `FetalModelEvaluation` and `ResearchResults`; `FetalScientificAnalysis.jsx` | `api.get('/fetal-ai/research/model-evaluation')` feeds a research section with epoch history, split sizes, held-out matrix, model status, and the FH-3K audit. The panel identifies the slot task and grouping limits. The montage prediction caption now uses the adapter's model name when available. | The live JPEG page showed 44.0% validation and 48.0% held-out slot results, five history rows, the matrix, FH-3K counts and the existing scientific graphs. |
| `backend/fetal_ai/dataset_validation.py`, `validate_dataset` and `pixel_digest`; `research/audit_fh3k.py`, `audit` | NumPy hashes decoded grayscale pixels to find duplicates independent of image metadata. Pandas groups by patient and split to detect leakage and test class coverage. Optional mask and physical-calibration checks validate shape, spacing and provenance. The FH-3K audit reuses the same grayscale hashing routine. Matching dimensions alone cannot establish anatomical registration. | Isolated fixtures detect conflicting duplicates, patient overlap, missing and wrong-size masks, incomplete coverage and invalid calibration. The bundled FH-3K JSON remains the original release audit. |
| `backend/fetal_ai/fcu_views.py`, `train` | `validate_dataset(splits, manifest.parent, VIEWS)` gates the patient-independent split. It also rejects duplicate transformed tensors, records epoch validation losses and accuracy, and uses PyTorch `ReduceLROnPlateau` and validation-based early stopping. The report records class counts and provenance, the SHA-256 of the manifest inputs and image bytes, and the checkpoint digest. | The CLI still rejects the blank manifest. No anatomical training or held-out accuracy was generated. |
| `backend/fetal_ai/resnet18_inference.py`, `prepare_image`, `checked_manifest`, `predict_view`; `inference.py`, `infer_region` | Training and inference share grayscale RGB conversion, margin cropping and torchvision ImageNet transforms. The adapter validates the exact task, class order, preprocessing version, checkpoint and evaluation digests, held-out patient split, approved thresholds, and per-class recall. `logits.softmax(0)` supplies model scores and predictions below the approved threshold return `Uncertain`. | Tests reject the numbered-slot report and verify abstention from uniform logits. The pilot remains disabled for anatomy and no anatomical checkpoint is configured. |
| `backend/tests/test_fetal_research_evaluation.py`; `frontend/tests/fetal-model-evaluation.mjs`; `.github/workflows/fetal-research-checks.yml` | Tests exercise the admission and abstention paths, data validation and React rendering from the existing reports. CI runs Python unittest, Node tests and the production build in separate jobs. | Local results recorded below. The workflow was created locally and has not run on GitHub. |

For verified training, place a reviewed `provenance.json` beside `annotations.csv` with `dataset_source`, `license`, `reviewed_by` and `scanner_overlays_removed: true` after preparing and inspecting the source images. The central crop and grayscale conversion reduce scanner cues but cannot guarantee removal of burned-in text or device signatures. This requires actual source review. Training writes a disabled inference manifest. Only an evaluated anatomical checkpoint with an explicit approval and thresholds should be configured via `ECHO_FETAL_RESNET18_MANIFEST`.

The isolated backend persistence suite exercised annotation save, edit, review, retrieval and export. Browser verification covered the new dashboard on the existing JPEG, without saving test annotations to that record.
Final local checks: backend 68/68, frontend 27/27, and production build passed. Vite reported the existing bundle-size and browser-data notices.

## Final live QA pass

- `frontend/src/components/FetalScientificAnalysis.jsx`: stale **Run analysis again** responses could replace the current image state. The handler now checks `segmentationRequest.current === request` before updating results, errors or loading state. The selected-image effect invalidates pending runs. It also removes a second automatic segmentation request that used the explicit confirmation flag for an OCR label. The backend already routes a unique source-labelled panel.
- `FetalScientificAnalysis.jsx`: graph deduplication formerly compared only name, value and unit. It now prefers `measurement_id` and otherwise compares image, panel, frame, phase, source and coordinates, so equal-valued annotations on different acquisitions can coexist.
- `backend/tests/test_fetal_persistence_integration.py`: the isolated test now saves both chamber pairs, checks ratios, and runs each configured distance label through calculation, authenticated approval, retrieval and CSV export. The calibrated fixture uses a 6×8-pixel displacement and 0.5 mm/pixel spacing, independently yielding a 5 mm distance. The temporary MongoDB process ran in the foreground on a separate port because macOS MongoDB does not support `--fork`. It was stopped after the test.
- Backend suite **68/68** passed against the isolated MongoDB database. Frontend **27/27** passed and the production build succeeded with the existing bundle-size and browser-data notices. GitHub Actions YAML parsed with both jobs present. No hosted Actions run was performed.
- Restarted both application servers, using the existing backend research launcher and frontend Vite start command. Checked the FOCUS and FetalCLIP file hashes against their manifests and checked the DPC checkpoint against the prior audit hash. Fresh browser analysis completed with nine panels and FetalCLIP output for all nine. Panel 2 remained selected. The seven scientific cards and dashboard rendered with no browser errors reported. OCR returned 46.6° and FOCUS returned 32.80% (2,439 / 7,436); DPC again withheld results. No anatomical ResNet18, five-class U-Net or landmark checkpoint is configured.
- Browser verification covered the real JPEG and retained controls. Write, review, retrieval and export were verified through the isolated API suite. A browser-driven annotation write and a real calibrated DICOM acquisition were not tested in this pass.
- `ECHO_AI_RESEARCH_DEMO.md` records the presentation sequence and distinguishes source text, automatic research predictions, and test fixtures.
- `frontend/tests/fetal-model-evaluation.mjs` and `fetal-scientific-graphs.mjs`: disabled Vite hot reload/WebSocket servers for server-rendered test fixtures to prevent test sockets colliding with the running demo. Final frontend tests passed 27/27 with the application left up.

## Anatomical model training and evidence gates

| File and function | Relevant code and why it changed | Scientific purpose and verification |
| --- | --- | --- |
| `backend/fetal_ai/model_evidence.py`, `dataset_fingerprint`, `chamber_protocol_passes` | `digest.update(...sha256_file(path)...)` binds annotations and source files to one dataset. Hashing decoded pixels catches duplicate scans saved under different filenames. The protocol checks a named reviewer, a matching dataset hash, at least ten independent patients and a threshold for each chamber. | Prevents exact image leakage and ties research eligibility to a reviewed evaluation. Regression fixtures reject duplicate pixels and mismatched protocol hashes. |
| `backend/fetal_ai/landmark_training.py`, `landmark_loss`, `train` | `log_probs = F.log_softmax(logits.flatten(2)[active], dim=-1)` distributes each landmark's score across image positions. Only annotated channels contribute. Training shuffles, checks coverage in each patient-independent split, lowers the rate by 0.5 after two stalled validation epochs and stops after six. It saves the best validation weights, epoch, losses, rates and dataset/checkpoint hashes. | Rewards localised Gaussian responses instead of low error over mostly empty backgrounds. Fixture tests show lower loss for a localised response and no loss contribution from an absent landmark. A synthetic run exercised training and evaluation only. |
| `backend/fetal_ai/landmark_inference.py`, `decode_landmarks`, `predict_endpoints` | `np.argmax(heatmap)` locates the peak inside the unpadded image. The shared decoder restores source coordinates and rejects nonfinite, uniform, boundary and coincident predictions. Runtime checks the held-out file, view, method-specific error limit, coverage of at least 90%, and the configured patient minimum of at least five. | Eligible landmarks can feed existing graph overlays and measurement calculations. Decoder fixtures verify rejection and offset-panel integration verifies source coordinate restoration. No landmark checkpoint was configured for the live JPEG. |
| `backend/fetal_ai/evaluate_landmarks.py`, `evaluate` | `predicted = decode_landmarks(...)` uses production decoding. Failed predictions count in the attempted denominator. `np.linalg.norm(delta * spacing)` gives a physical distance only with valid calibration, and the existing axis convention handles angles. The evaluator reconstructs the training patient split and checks file hashes. | Reports attempted, valid, failed, coverage, patient counts, MAE, unit and provenance. Synthetic integration verifies training through held-out evaluation and rejection of changed checkpoint or dataset bytes. |
| `backend/fetal_ai/chamber_training.py`, `load_annotation_manifest`, `ChamberMaskDataset`; `backend/fetal_ai/train_chambers.py`, `train` | The input manifest accepts additional authorised sources with explicit mapping provenance, permission, reviewers and patient IDs. `cross_entropy + multiclass_dice_loss` remains the training objective. Nearest-neighbour mask resize preserves integer class labels. The best validation checkpoint is bound to the input and patient split hashes. | Supports the reviewed five-class Echo AI schema while preserving the existing U-Net. Existing fixtures verify pairing, label IDs, patient splits and the combined loss. |
| `backend/fetal_ai/evaluate_chambers.py`, `evaluate`, `verify_dpc_class_mapping` | `matrix += confusion_matrix(truth, prediction)` scores masks at source resolution after removing letterbox padding. The evaluator checks training provenance and applies `--acceptance-protocol`. If supplied, the DPC comparison requires its own reviewed checkpoint-specific one-to-one mapping and paired patient-level improvement. | Records chamber Dice, IoU, confusion matrix and patient/image counts. The absolute gate accepts only reviewer-supplied thresholds and eligible held-out results. The tests use isolated fixtures for the gate and confusion-matrix math. |
| `backend/fetal_ai/chamber_segmentation.py`, `_load_reviewed_model` | The loader checks agreement among checkpoint, evaluation, dataset and split hashes, then rechecks the approved protocol. The existing NumPy area code counts pixels belonging to each chamber only after the technical mask checks. | The existing chamber cards can show valid same-frame ratios and calibrated areas. Rejected masks remain in diagnostics. The loader and mask tests cover disabled models and invalid mask geometry. On the JPEG, both DPC chamber comparisons withheld values. |
| `backend/fetal_ai/inference.py`, `focus_segmentation`; `backend/fetal_ai/evaluate_focus_external.py`, `evaluate`, `focus_reference_audit` | `mask_callback(heart.copy(), thorax.copy())` exposes the restored masks to a local evaluator without changing production quality checks or API fields. The evaluator counts boolean intersections and unions, computes ratio error only for eligible measurements, and counts both failed and withheld cases in coverage. Exact image overlap is rejected separately from the requirement for documented patient independence. | The existing FOCUS card retains its overlay and research ratio. Tests cover overlap, coverage and checkpoint provenance. The official archive audit ran against its published checksum. |
| `backend/tests/test_model_evidence_gates.py`; `backend/tests/test_landmark_pipeline.py` | Tests use isolated tensors and temporary files to verify soft-target loss, heatmap rejection, duplicate detection, patient coverage, protocol gating and tamper detection. | These tests check software behavior. The synthetic values are excluded from research and clinical results. |

The chamber acceptance protocol requires `reviewer`, `dataset_sha256`, `minimum_patient_count` (at least 10) and `minimum_dice` keyed by the four full anatomical class names. The landmark inference manifest needs explicit reviewer approval and per-measurement `max_measurement_mae` values in the units reported by the held-out evaluation.

The official FOCUS archive audit ran with MD5 `6dbe819b119b58765e71b83a2d3c871f`. Mean reference-mask ratios were **24.5708%** (200 training images), **25.3672%** (50 validation images) and **23.4079%** (50 test images). These are annotation-derived reference dataset statistics.

A fresh browser run on `fetal_echo_image.jpeg` extracted nine panels and retained Panel 2. The OCR card showed **46.6°**, with **15°–55°** printed on the source. FOCUS showed a 384×384 model input, its segmentation overlay, and the **32.80%** unverified ratio (2,439 heart / 7,436 thorax source pixels). The loaded `focus-v3-384` checkpoint retains the original version string “FOCUS focus-v2 384px fine-tuned from 256px checkpoint”. Both DPC chamber cards displayed Panel 2 with results withheld after class 0 occupied **93.7%** and a mask touched the edge. Ventricular dimensions, valve diameters and great-vessel diameters showed their existing annotation controls. No landmark model or valid physical calibration was available for this JPEG.

Local artifacts checked for execution include the official FOCUS archive, the configured FOCUS/FetalCLIP and DPC checkpoints and existing research directories. Completing new model training and independent evaluation requires reviewed, patient-grouped five-class chamber masks, reviewed protocol-specific landmark coordinates with suitable calibration, and an independent approved heart/thorax cohort for FOCUS. No new model performance was measured on synthetic fixtures.

The chamber loader preserves stored mask indices even for palette PNGs. `np.asarray(source_mask)` reads the class IDs before any colour conversion, and nearest-neighbour resize keeps the IDs intact. The existing chamber training test now uses a palette with identical display colours across all indices and verifies that all five labels survive.

Final checks passed **73/73 backend tests**. The frontend had no code changes. Both local servers returned HTTP 200 after the final backend restart. The active FOCUS checkpoint SHA-256 matched its manifest, `d80d80ddda885781c340702b738da0377e4fc48771a2b9d431c3eb3226a37a90`.

## FOCUS five-class chamber annotation batch

- `backend/fetal_ai/focus_review.py` verifies the archive against the published checksum and serves original images in groups of ten. `rasterize_chamber_contours(body.contours, (width, height), bounds)` uses the existing polygon and NumPy mask checks. The research SQLite store preserves source paths, class mapping, reviewer identity, reasons, timestamps and every correction or decision. `BEGIN IMMEDIATE` prevents two simultaneous writes from replacing the same revision. The existing reviewer credential is required.
- `backend/fetal_ai/routes.py` keeps the existing export endpoint. `groups[source_id]` comes from the approved archive-specific linkage file instead of using an Echo AI patient's ID as evidence for a public dataset image. Export combines eligible review batches and legacy approved annotations, rechecks legacy image provenance and rejects duplicate approved masks for a source. Only current approved masks with verified grouping enter the ZIP.
- `backend/fetal_ai/train_chambers.py` requires documented FOCUS patient grouping before building patient-independent splits. Training checks the evidence record and includes it in the trained manifest. The existing PyTorch network, loss, inference eligibility and quality controls remain in use.
- `frontend/src/components/FocusChamberReview.jsx`, `FetalContours.jsx`, `FetalScientificAnalysis.jsx` and `frontend/src/api/workspaceService.js` open the batch with one credential. The contour editor uses original image coordinates, switches among LV, RV, LA and RA, and shows the generated mask alongside the image. Saved revisions load when a scan is reopened. Approval requires a saved mask and is disabled when contour or phase edits are pending. Review stays outside the patient and visit workflow.
- `FOCUS_CHAMBER_REVIEW.md` and `backend/research/echo_ai_chamber_training_colab.ipynb` give the reviewer steps, glossary and runnable training and held-out evaluation commands. The code bundle contains 11 Python files. The local notebook cells compiled and both training and evaluation command-line entry points opened from an extracted copy of the bundle.
- `backend/tests/test_focus_review_batch.py`, `test_fetal_persistence_integration.py` and `test_chamber_training_pipeline.py` exercise authentication, batch paging, annotation revision, explicit approval and rejection, export eligibility, five label IDs and rejection of training with undocumented grouping. Their masks and reviewer identities are isolated software fixtures.
- The extraction matched all 1,500 original archive files byte for byte, including 300 ultrasound PNGs and the corresponding published annotations. In a browser harness using the shipped component and an isolated credential and database, the first ten genuine source images were listed. Images 001 and 002 loaded through the navigation controls, and approval remained disabled before a mask was saved. No genuine source was annotated or approved during testing. The live backend loaded the updated route and returned 401 to a request without a reviewer credential.
- Final verification passed 74 backend tests, 27 frontend tests and the production build. Colab execution awaits an approved, patient-grouped export and a predeclared evaluation protocol.

## FOCUS browser check on 2 December 2026

The browser audit was completed against the application on ports 3000 and 8002. FOCUS review used `/tmp/echo-browser-test.oB5Wey/review.sqlite3`, a test-only reviewer, and a test-only patient-group file. No patient record or production annotation was edited.

| # | Workflow | Expected result | Actual result and evidence | Result |
| --- | --- | --- | --- | --- |
| 1 | Open first ten FOCUS images | Batch lists 001–010 | Browser listed `training/images/001.png` through `010.png`; authenticated batch API returned 200 with 10 entries. | Pass |
| 2 | Load each original image | Each image is visible at its source path | Selected 001–010 in the browser; each displayed its ultrasound. Source retrieval returned 200. Browser screenshots captured the source images. | Pass |
| 3 | Next/Previous and batch boundaries | Navigation crosses 001↔002 and 001–010↔011–020 correctly | 001/002 loaded through Next/Previous; Next batch showed 011–020; Previous batch returned 001–010. Authenticated batch requests returned 200; unauthenticated batch returned 401. | Pass |
| 4 | LV contour drawing | LV contour can be drawn and appears in its class colour | Drew a four-point synthetic LV contour on a public source image; the browser rendered it in the LV colour. | Pass |
| 5 | RV contour drawing | RV contour can be drawn separately | Drew a separate four-point synthetic RV contour; it rendered in the RV colour. | Pass |
| 6 | LA contour drawing | LA contour can be drawn separately | Drew a separate four-point synthetic LA contour; it rendered in the LA colour. | Pass |
| 7 | RA contour drawing | RA contour can be drawn separately | Drew a separate four-point synthetic RA contour; it rendered in the RA colour. | Pass |
| 8 | Undo and Clear Boundary | Undo removes the last point; Clear removes the active boundary | Added a point, used Undo, then Clear; the point count returned to four and then zero. | Pass |
| 9 | Five-class mask and alignment | Mask is coloured, aligned, and preserves labels 0–4 | The browser showed source and categorical-mask previews side by side. Exported PNGs were both 959×661; NumPy found mask IDs `[0, 1, 2, 3, 4]`. | Pass |
| 10 | Overlapping contours | Invalid overlap is rejected and not persisted | Browser displayed “Chamber contours overlap; correct the boundaries before saving.” A live API retry returned 422; source 004 remained with zero review records. | Pass |
| 11 | Save and refresh | Saved contours return after refresh | Saved synthetic contours on source 001, refreshed, and retrieved both annotation revisions. Source retrieval returned 200; the edited point coordinate was restored. | Pass |
| 12 | Approve, reject, correct, and audit | Reviewer decisions and correction history persist | Source 001’s original revision was approved, then its correction became pending; source 002 was rejected; source 003 was approved. The browser displayed reviewer, timestamps and reasons. Live synthetic API lifecycle on source 005 returned 200 for save, approve and reject, then 200 for retrieval. Unauthenticated batch/review requests returned 401. | Pass |
| 13 | Export with patient grouping | Approved, grouped image/mask pair downloads | Browser reported “Downloaded current approved FOCUS image and mask pairs.” Export API returned 200; ZIP manifest contained source 003 with the isolated synthetic patient group and reviewer. | Pass |
| 14 | Exclude pending, rejected, superseded, or invalid masks | Only current approved, eligible masks export | The ZIP contained only current approved source 003. It excluded pending corrected source 001 (including its superseded approved revision), rejected sources 002 and 005, unreviewed/overlap-rejected source 004, and the remaining unreviewed images. | Pass |

The mask image and original image were inspected as PNGs, not just as browser thumbnails. The categorical mask is single-channel and contains indexed values 0–4. The browser export was the genuine FOCUS source image paired with synthetic contours; it is a software fixture, not an expert annotation and must not be treated as training ground truth.

### Browser console

Chrome DevTools showed two React Router future-flag warnings and one `runtime.lastError` from the separate `iframe/?app=tooltip` integration. No Echo AI application exception appeared. These warnings and the tooltip extension error were not changed because they are unrelated to the FOCUS review workflow.

### Test suites and server status

- Backend: **74/74 tests passed** using `~/echo-ai-models/py311/bin/python -m unittest discover -s tests -v`. The port-8002 `api311` environment lacks PyTorch and Pandas, so the full suite was run in the existing `py311` research environment; no dependencies were installed.
- Frontend: **3/3 tests passed** using `node --test tests/*.test.js`. The frontend package has no `test` script; these are all checked-in frontend test cases.
- Production build: `npm run build` passed. Vite reported the existing large-chunk warning and stale Browserslist data.
- Live services: frontend `/images#measure-panel` and backend `/health` both returned HTTP 200 after testing; listeners remained on ports 3000 and 8002. The Echo AI review page was left open.
- Patient isolation: the browser workflow used the dedicated temporary FOCUS SQLite store and synthetic patient-group fixture. The FOCUS review route reads that store rather than the clinical patient database. The browser had no patient annotation or report save action performed during these tests. The existing patient-independent split regression test passed in the backend suite; the temporary browser fixture itself only mapped training examples and does not establish real FOCUS patient identity.

No application code fix was needed: all 14 requested workflows passed. The remaining limitation is evidentiary, not a software test failure: the synthetic contour fixture only verifies the annotation, review and export software. It does not provide expert-reviewed FOCUS labels or clinical validation.

## Biomedical image and checkpoint audit on 2 December 2026

Local [nine-panel contact sheet](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/nine-original-panels.png), [FOCUS images and masks](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/upload-1/focus.png), [raw DPC diagnostics](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/upload-1/dpc.png), [DPC overlays using the publication-derived mapping](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/dpc-jpeg-mapping-audit.png), and [published reference comparison](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/published-dpc-comparison.png). Experimental prediction and overlap files are outside the application storage.

- The JPEG had nine panels. The live browser showed their source images and loaded the source, preprocessed input, mask and overlay for both segmentation models. Panel 2 was already confirmed as four-chamber. FetalCLIP's top output for that panel was aortic arch (cosine similarity 0.214), so it could not establish the view. The supplied PNG uploads are differently formatted copies of the same montage; they provide a sensitivity check, not independent cases.
- FOCUS v3 (`d80d80ddda885781c340702b738da0377e4fc48771a2b9d431c3eb3226a37a90`, 384 × 384) passed technical checks on Panel 2 and produced **32.80%** (2,439 heart / 7,436 thorax pixels). The reformatted copies returned **27.89%** and **27.87%**. Across 50 annotated images in the original FOCUS test partition, production inference yielded 50 ratios, heart Dice/IoU **0.910/0.837**, thorax Dice/IoU **0.939/0.886**, and ratio MAE **2.51 percentage points**. This is a re-evaluation of the prior test partition. The JPEG has no expert reference mask, so its error is unknown. [Per-image FOCUS scores](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/focus-test-results.json). [Dataset](https://zenodo.org/records/14597550).
- DPC checkpoint `71c0a03ef653d153976c02d32c004c4df34ef32af43e3e251a5649db90ff8aa8` loaded all 773 tensors strictly into the released architecture. Its finite `[1,5,224,224]` output came from the author RGB/224 × 224/[-1,1] path. In five published Figure 6 ultrasound/ground-truth pairs, the same mapping was the best match to both the expert mask and the paper's DPC mask: **0 background, 1 RA, 2 RV, 3 LA, 4 LV**. Figure 1 supplies the colour labels. Approximate chamber mean Dice/IoU against the rendered reference were **LV 0.903/0.825, RV 0.907/0.836, LA 0.894/0.816, RA 0.922/0.859**. This is a channel audit on compressed figures with mapping selection on the same cases. Original indexed masks, patient grouping and independent evidence were unavailable. [Paper](https://link.springer.com/article/10.1007/s40747-023-00968-x). [Per-channel overlap matrices](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/dpc-published-reference-results.json).
- The old paper-order assumption treated JPEG class 0 as LV. Class 0 covered **93.7%** and all **580** perimeter pixels. Reapplying the same checks with the publication-derived background explains both flags. On five expert whole-heart FOCUS masks, **94.9–98.4%** of class 0 lay outside the reference heart. This supports the background finding while leaving exact chamber boundaries uncertain. Under the proposed order, every JPEG chamber region had two disconnected components. LV/RV changed from **0.963** to **1.114 / 0.955** and LA/RA from **1.865** to **1.398 / 2.057** across the two reformats. These dimensionless values describe unreviewed model masks in the audit only. [Whole-heart sanity check](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/dpc-coarse-heart-reference.json). [Sensitivity results](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/format-sensitivity.json).
- The author transform, alternative interpolation, letterboxing and text cleanup put **93.50–93.97%** of the JPEG panel in class 0. Cleanup changed **0.59%** of the restored labels. The five author JPEG examples had class-0 coverage of **85.67–90.87%**, and decoding their logits with or without softmax gave identical class IDs. The authors distributed those five images without paired masks. These experiments make a loading or interpolation fault an unlikely explanation for the class-0 warning, while leaving anatomical generalisation on the uploaded panel unresolved. [Inference and preprocessing run](/Users/user/echo-ai-models/biomedical-audit.JHFwSi/montage-and-dpc-results.json).

| Measurement | Source view evaluated | Result |
| --- | --- | --- |
| Cardiac axis | Panel 2, four-chamber | No evaluated landmark model. The browser's 46.6° came from the printed header and was excluded from independent anatomical results. |
| Cardiothoracic area ratio | Panel 2, four-chamber | FOCUS **32.80%** research candidate. Mask containment and edge checks passed. |
| LV/RV area comparison | Panel 2, four-chamber | Archived numbered DPC mask. Candidate overlay with proposed names available locally. An expert comparison for this JPEG is unavailable. |
| LA/RA area comparison | Panel 2, four-chamber | Same DPC evidence limits. The browser withheld the automatic comparison. |
| Ventricular dimensions | Panel 2, four-chamber | Landmark request returned HTTP 503. Physical calibration unavailable. |
| Valve diameters | Panel 2 mitral/tricuspid, Panel 4 aortic, Panel 5 pulmonary | Correct view-specific landmark requests returned HTTP 503. Physical calibration unavailable. |
| Great-vessel diameters | Panel 5 pulmonary artery, Panel 7 ductal arch, Panel 8 aorta/isthmus, Panel 9 SVC | View-specific landmark requests returned HTTP 503. Physical calibration unavailable. |

**Correction.** `backend/fetal_ai/routes.py`, `review_chamber_classes` and `get_analysis`, now call `assess_prediction_quality(labels, background)` using the authenticated mapping for both save and reload. That NumPy check tests the same class counts and perimeter pixels with the confirmed definition of foreground. The dominance cutoff, boundary rule, and locked mapping checks remain in force. `frontend/src/components/FetalScientificGraphs.jsx`, `ChamberClassReview`, lets a reviewer submit a changed background for that recheck and keeps a failed locked mapping in the reject flow. The browser displayed the updated review instruction. The running backend was kept read-only for the patient audit and the corrected Python route was verified in an isolated test, with 14 focused backend checks, 23 frontend graph checks, and a successful build. The regression rejects a real foreground pixel at the edge even after background correction.

**Training and evaluation dependency.** FOCUS supplies expert heart/thorax masks. No authorised local dataset supplied original indexed LV/RV/LA/RA/background masks with patient groups and independent test cases, or calibrated measurement-specific landmark endpoints. The existing U-Net and landmark model were therefore left untrained in this audit. FETUS 2026 is a relevant candidate for anatomical segmentation. Its public baseline describes encoder weights and labelled masks in a separately distributed dataset. A challenge implementation documents the required data agreement and lists its trained segmentation weights as pending. FetalCLIP reports a separately trained four-chamber decoder on private GE data. GRIT-OBB provides oriented boxes, which cannot be used as area masks or diameter endpoints. [FETUS baseline](https://github.com/Cola-shao/FETUS-Challenge-ISBI2026). [Terms and checkpoint status](https://github.com/hwu918945-alt/isbi-2026-FETUS-Semi-Seg-CHDClassification). [FetalCLIP paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC13642926/). [GRIT-OBB paper](https://www.mdpi.com/2306-5354/13/11/1301).

## Measurement-card view and model gating correction

| File and function | Change and purpose | Verification |
| --- | --- | --- |
| `backend/fetal_ai/routes.py`, `response`, `calculate_landmark_measurement` | The analysis response supplies the backend's `LANDMARK_VIEWS` mapping and whether an evaluated landmark manifest is configured. Axis measurements require a vertex and two direction points. Distance measurements reject an extra reference point. This keeps each measurement attached to an appropriate view and prevents a two-point distance from being stored as an angle. | Backend suite ran 88 tests. 85 passed; three Google authentication tests errored because `google-auth` is declared in `requirements.txt` but missing from the local Python environment. Relevant measurement, inference, persistence and graph backend cases passed. |
| `frontend/src/components/FetalLandmarks.jsx`, `FetalScientificGraphs.jsx`, `FetalScientificAnalysis.jsx`, `ScientificBarChart.jsx` | Filter landmark choices by the backend view map, show model inference only when an evaluated manifest is configured, clear unfinished marks when the view or panel changes, draw cardiac-axis rays from their shared vertex, and attach axis tools to the axis card. Panel-specific FOCUS output stays associated with its source image and region while other panels are selected. The seven existing cards and their evidence gates remain. | Frontend suite passed 30/30 and the production build passed. Browser opened the analysis route but could not reach the cards: the selected test patient's visit selector returned no options. No patient annotation or measurement was saved. |
| `render.yaml`, `README.md`, Render Blueprint setup | The frontend static service uses the documented relative `./dist` publish path and reproducible `npm ci` build. Removed `region` from the static service, where Render does not support it. Clarified that `staticPublishPath` and `routes` belong to a Render Blueprint's `runtime: static` service, not the backend web-service form. | Ruby YAML parsing and a structural check passed. Render's current Blueprint reference lists both properties for static sites. The repository file is valid as a Render Blueprint; the reported validation message is consistent with using a non-Blueprint or web-service-only schema. |

## Research model training readiness audit — 2 December 2026

The reviewed FCU manifest at `/Users/user/echo-ai-models/fcu-view-annotation/annotations.csv` contains 150 existing images and 30 sample folders. All 150 anatomical-view labels, reviewer identities and patient IDs remain blank; all rows are unverified. `verified_rows()` correctly rejects the manifest with `No verified views with confirmed patient grouping`. The current ResNet18 artifact remains a file-slot pilot (48% held-out file-slot accuracy) and is disabled for anatomical inference. Sample-folder IDs are not accepted as patient IDs.

No five-class chamber `dataset.json` or landmark `landmark-dataset.json` was found under `~/echo-ai-models`. The FOCUS dataset contains whole-heart/thorax masks and cannot supply LV, RV, LA, RA, valve, vessel or cardiac-axis labels. Therefore no chamber or landmark training or independent anatomical evaluation was run. No model weights or predictions were modified. Existing FOCUS v3 remains available for its heart/thorax research workflow; its prior held-out metrics are documented above.

Focused software regression: `test_fcu_views`, `test_chamber_training_pipeline`, `test_landmark_pipeline` and `test_model_evidence_gates` passed **24/24**. The synthetic training tests verify software mechanics only; they are not anatomical performance results. Completing the labels requires a qualified reviewer to classify the FCU views, confirm patient grouping, and provide reviewed four-chamber masks and measurement-specific landmark coordinates with acquisition/calibration metadata. A cardiologist must separately approve the evaluation protocol and validation conclusions.

## Source linkage and model robustness audit — 2 December 2026

### FOCUS-to-FETAL_PLANES source linkage

**File: `backend/fetal_ai/link_focus_planes.py`**  
**Functions:** `decoded_image_hash`, `read_source_metadata`, `index_source_images`, `link_rows`, `build_linkage_report`.

```python
if len(candidates) == 1 and candidates[0]["patient_id"]:
    result.update({"patient_id": patient, "match_status": "matched_unique"})
elif len(candidates) > 1:
    result["match_status"] = "ambiguous_multiple_source_images"
```

The helper hashes the decoded grayscale pixels and image shape, then matches them to the official source metadata. It assigns a patient group only for one exact pixel match with a documented patient number. Ambiguous and unmatched images retain blank patient IDs. NumPy handles canonical pixel arrays and Pandas handles the metadata/report table.

**File: `backend/tests/test_fetal_planes_linkage.py`**  
Four tests cover equivalent decoded grayscale pixels across PNG modes, unique documented patient recovery, duplicate-source ambiguity, and unmatched images. **Result: 4/4 passed.**

The official [FETAL_PLANES_DB record](https://zenodo.org/records/3904280) documents 12,400 broad screening images with patient and acquisition metadata, but its six labels do not distinguish specific cardiac views. The 2.1 GB archive is not present locally. Shell retrieval timed out with curl exit 28, and the browser request to Zenodo also timed out. Therefore no real-image match counts or patient groups are claimed, and no linkage CSV was generated. The module is ready to produce matched, unmatched and ambiguous rows once the official archive is available.

### FOCUS v3 preprocessing robustness

**File: `backend/fetal_ai/validate_focus_robustness.py`**  
**Functions:** `prepare_variant`, `restore_mask`, `evaluate`, `_save_first_case`, `_save_graph`.

```python
rows = np.arange(source_height) * height // source_height
columns = np.arange(source_width) * width // source_width
return cropped[rows[:, None], columns] != 0
```

The audit evaluates the existing FOCUS checkpoint across production 384px letterboxing, 256px/512px letterboxing, 384px stretch, z-score normalization, PNG re-encoding and JPEG quality 95/80. The mask restoration now uses the same floor-index coordinate transform as production inference. Each variant reports heart/thorax Dice and IoU, QC coverage, QC-gated ratio error, and mask difference from production. It does not change the checkpoint, quality gates or application data.

The graph is a dependency-free SVG, and the original/reference/prediction comparison is a PNG contact sheet. Missing ratio results remain labelled as unavailable rather than being drawn as zero.

**File: `backend/tests/test_focus_robustness.py`**  
Six tests cover all preprocessing output shapes, original-coordinate restoration, parity with the production floor-index transform, edge/containment rejection, Dice/IoU calculations and SVG missing-data rendering. **Result: 6/6 passed.**

The actual configured checkpoint was `FOCUS focus-v2 384px fine-tuned from 256px checkpoint; best validation epoch 26`, SHA-256 `d80d80ddda885781c340702b738da0377e4fc48771a2b9d431c3eb3226a37a90`. It was evaluated on the existing 50-image FOCUS test partition already used for prior model evaluation; this is a preprocessing robustness experiment, not independent or clinical validation.

| Input pipeline | Heart Dice / IoU | Thorax Dice / IoU | Ratio MAE (pp) | QC eligible |
| --- | ---: | ---: | ---: | ---: |
| Production letterbox 384 | 0.9099 / 0.8370 | 0.9386 / 0.8865 | 2.5119 | 50/50 |
| Letterbox 256 | 0.8663 / 0.7814 | 0.9357 / 0.8829 | 2.5056 | 48/50 |
| Letterbox 512 | 0.8748 / 0.7822 | 0.8899 / 0.8070 | 2.8800 | 50/50 |
| Stretch 384 | 0.8352 / 0.7281 | 0.8719 / 0.7805 | 3.0266 | 49/50 |
| Z-score letterbox 384 | 0.7139 / 0.5874 | 0.7968 / 0.6821 | 4.5020 | 29/50 |
| PNG round-trip | 0.9099 / 0.8370 | 0.9386 / 0.8865 | 2.5119 | 50/50 |
| JPEG quality 95 | 0.9099 / 0.8369 | 0.9385 / 0.8864 | 2.5120 | 50/50 |
| JPEG quality 80 | 0.9099 / 0.8370 | 0.9384 / 0.8862 | 2.5044 | 50/50 |

**Actual uploaded JPEG, Panel 2:** The active FOCUS checkpoint ran at `[1, 1, 384, 384]`; predicted cardiac area was 2,439 pixels, thoracic area 7,436 pixels, and the contained research ratio was 32.7999%. No calibration was present, so the areas remain pixel². Existing checkpoint evaluation metadata reports 50 prior test images, mean heart Dice 0.90975, thorax Dice 0.94098 and ratio MAE 2.5032 pp. The current production-path re-evaluation reports heart Dice 0.90992, thorax Dice 0.93859 and ratio MAE 2.5119 pp. The small differences are explained by metric geometry: the training-time `evaluation.json` computes overlap on the 384px letterbox grid, while this audit restores masks to each original image's pixel coordinates, matching application inference. The audit report is `~/echo-ai-models/focus-v3-384/robustness/focus-robustness.json`.

### DPC-MSGATNet actual-panel investigation

The existing DPC checkpoint `~/echo-ai-models/dpc-msgatnet/author-checkpoint.pth` (SHA-256 `71c0a03ef653d153976c02d32c004c4df34ef32af43e3e251a5649db90ff8aa8`) ran on the source-caption-confirmed four-chamber Panel 2, source bounds `[148, 0, 143, 149]`. The output tensor was `[1, 5, 224, 224]`; after resizing to original panel coordinates, numerical class counts were `0: 19955`, `1: 156`, `2: 461`, `3: 291`, `4: 444`. Numeric class 0 occupied 93.65% and touched the image edge. Under the configured unverified map this fails the existing 80% dominance and edge checks, so anatomical measurements stay withheld. Class 0 had one connected component; classes 1–4 each had two small components. This establishes a poor/uncertain output on this JPEG, but does not establish the semantic cause. No expert-labelled indexed mask exists locally to confirm the class mapping or compute chamber Dice/IoU.

The original panel, model-preprocessed panel, predicted indexed mask, numeric-only overlay and JSON report were saved outside the application under `~/echo-ai-models/biomedical-audit.JHFwSi/dpc-panel2-investigation/`. Numeric IDs are shown without assigning chamber names. The patient database and persisted annotations were not touched.

### SonoNet and other dataset audit

The [SonoNet PyTorch repository](https://github.com/rdroste/SonoNet_PyTorch) documents SN16/SN32/SN64 and a 14-class plane classifier. Its test preprocessing crops rows 115–734 and columns 81–874, resizes to 224×288, averages RGB to grayscale, then subtracts mean and divides by standard deviation (scaled by 255). The labels include 3VV, 4CH, abdomen, LVOT and RVOT, but not 3VT, five-chamber, ductal arch or chamber masks. The local checkpoint search found no SonoNet `.pth`/`.npz` file. The PyTorch repository has no published license in its repository listing; the separate original [SonoNet weights repository](https://github.com/baumgach/SonoNet-weights) is Apache-2.0 and distributes Theano/Lasagne `.npz` weights. I did not run unlicensed/missing PyTorch artifacts or install the legacy framework.

FetalCLIP was run fresh on all nine extracted panels using the configured non-commercial research checkpoint, SHA-256 `90916caa408baf9374ee3f8c1533463331a4ace37a13e61385e782905b35c310`. Its scores are cosine similarities, not calibrated probabilities. The top prediction matched the source label only for the short-axis Panel 5 and aortic-arch Panel 8. Panel 2 was top-ranked as Aortic arch (0.2137); Four-chamber was third (0.2001). The complete per-panel scores are in `~/echo-ai-models/biomedical-audit.JHFwSi/fetalclip-panel-comparison.json`. These remain unverified research predictions.

Dataset findings: [Heartbeat](https://github.com/BCV-Uniandes/Heartbeat) provides patient-grouped view-classification images (3VT, 4C, LVOT, RVOT) behind an affiliation-verified academic access request, not chamber masks or measurement landmarks. [FETUS 2026](https://cola-shao.github.io/dataset/) describes multi-view cardiac segmentations and biometric parameters; access to its challenge data requires the challenge's access terms and was not bypassed. [FeEcho4D](https://feecho4d.github.io/Website/) describes 52 annotated 4D subjects with patient IDs, LV cavity/MYO masks, cardiac timing and spacing for non-commercial research. It does not label all four chambers, valves or great vessels, and no archive is local. No training, dataset conversion, or performance claim was made from inaccessible files.

### Verification

- Full backend unittest suite: **86 tests passed** after the coordinate-transform correction.
- Focused pytest suite for robustness and source-linkage: **10 tests passed**.
- Existing FOCUS comparison/diagnostics tests: **3 tests passed** in the research Python 3.11 environment.
- Actual FOCUS inference: completed on the uploaded JPEG Panel 2 and all 50 existing FOCUS test images under the 8 configured preprocessing variants.
- Actual FetalCLIP: completed on the nine extracted panels; scores and disagreement report saved as above.
- DPC-MSGATNet: completed on actual Panel 2; invalid mask remained rejected by the unchanged QC gates.
- SonoNet: not run; no local checkpoint and the PyTorch repository's code license is not declared.
- FETAL_PLANES_DB linkage: software tests passed, but real matching awaits its unavailable archive.

These results are software/model experiments. They do not establish clinical accuracy or cardiologist approval.
