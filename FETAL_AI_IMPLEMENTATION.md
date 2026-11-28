# Fetal AI implementation progress

Branch: `feature/fetal-cardiac-scientific-analysis`. Research prototype; not for clinical use.

## Completed
- Created local branch; preserved existing untracked uploads.
- Fixed upload response contract and saved media records with patient/visit association. Random storage names avoid overwrites. Visit ownership is checked.
- Added a research-only tab gated by a Fetal Echo visit, with image selection, temporary manual labels for nine views, missing-view indicators, and explicit unavailable states.
- Added standalone calibrated distance, vector angle, fractional shortening, myocardial performance index, pulsatility index, resistance index, and Z-score formulas.

## Remaining
- Persist manual classifications; support DICOM decoding, automatic analysis and scientific image quality.
- Implement all requested model architectures, training utilities, segmentation, scientific graphs and remaining numerical utilities.
- Implement secure, audited review and approval, measurements and corrections, patient-matched report transfer, examination confirmation and historical data.
- Add clinical validation, protection of patient images and authentication/authorization. Existing static uploads are publicly served; this is not suitable for patient deployment.
- Validate algorithms, units, reference ranges and workflows with a chief cardiologist; assess regulatory requirements before clinical use.
- Review all requested requirements in the original task; this is an incomplete foundation, not a clinical system.

## Test results
- Frontend production build passed (Vite reported a bundle-size warning).
- Python compileall passed.
- Formula smoke checks passed for distance, fractional shortening, MPI, PI, RI and Z-score.
- Upload integration, DICOM, clinical workflow and browser tests have not been performed.

## 2026-11-27 continuation

### Data flow and endpoints
The existing uploader saves a random-named original plus a media record; visit ownership is checked. For fetal visits, PNG/JPEG files receive basic content checks and a 50 MB size limit. The research tab selects images by patient and visit. `POST /api/fetal-ai/images/{id}/analyse` decodes a PNG/JPEG or supported single-frame monochrome DICOM, stores technical image statistics and metadata in `fetal_ai_analysis`, and returns structured unavailable states. `GET /api/fetal-ai/images/{id}` retrieves them. `PUT /api/fetal-ai/images/{id}/classification` saves an unverified manual view. Analysis rejects images without a matching Fetal Echo visit. It does not provide access control.

Image processing uses Pillow and NumPy; originals are never edited. Statistics are min-max normalized mean, standard deviation, discrete-Laplacian variance, histogram entropy and nonzero pixel fraction. The latter is not a validated ultrasound signal-coverage measurement. They do not determine clinical quality. Pixel spacing is deliberately not treated as reliable ultrasound calibration. Cropping and resizing helpers exist, but processed images are not stored. DICOM compressed pixel support depends on installed decoders and has not been tested. No video or dynamic physiology analysis is performed.

### Research architectures
`classification.py`, `segmentation.py` and `dataset.py` contain untrained CNN, small U-Net, Dataset/DataLoader, explicit training and evaluation examples. They are not connected to inference, do not provide predictions, and have not been tested here because PyTorch is not installed. Optional dependencies are in `backend/fetal_ai/requirements-research.txt`. Suitable weights and independent clinical validation remain required.

### Formulas and constraints
Distance = sqrt((dx*sx)^2+(dy*sy)^2) in mm with verified mm/pixel spacing. Signed angle = atan2(cross, dot) in degrees; clinical axis convention needs validation. Polygon area = absolute shoelace sum / 2 in squared coordinate units. Mean = sum/n; population SD = sqrt(sum((x-mean)^2)/n). Min-max normalization = (x-min)/(max-min), constant images yield zero. Heart rate = 60 / cycle duration in seconds (beats/minute), requiring time-resolved data. Fractional shortening = 100*(end-diastolic diameter - end-systolic diameter)/end-diastolic diameter. MPI = (isovolumic contraction time + relaxation time)/ejection time. PI = (peak systolic - end diastolic)/mean velocity; RI = (peak systolic - end diastolic)/peak systolic velocity. Z = (value - reference mean)/reference SD, only with an approved, applicable reference model. Formulas are standalone, not clinical outputs, and require specialist validation and correctly calibrated inputs.

### Actual verification
- Frontend `npm run build`: passed, with Vite bundle-size warning.
- `python3 -m unittest discover -s tests -v` from backend: two tests passed. Checks included original PNG byte preservation, corrupt PNG rejection, patient/visit mismatch rejection, analysis response, manual label persistence, and missing-calibration rejection.
- Python compileall passed. Browser, JPG, DICOM, video, model inference, graphs, authorized review and report integration have not been tested.

### Outstanding blockers and work
- The application has no established authenticated authorization or protected image storage in this workflow; `/uploads` serves originals publicly. Do not use patient data or enable clinical approval until access controls and audit requirements are designed and implemented.
- Implement reliable supported DICOM and video validation, DICOM metadata and calibrated region handling, input size streaming, and non-PNG/JPEG format validation. Current upload accepts other file types without scientific validation. Research processing is currently triggered on image selection, not upload.
- Implement trained and validated models, confidence and uncertainty, annotation editing, measurements with provenance, signal processing, scientific graphs, reference models, findings with evidence, fetus-specific history, audit history, verified report transfer, and safe conflict handling. Manual labels are unverified; editing them is not audited.
- A chief cardiologist must approve clinical methods, calibration, reference models, validation protocols, decision criteria and reporting; applicable regulatory assessment remains necessary. See https://www.asecho.org/guideline/fetal-echo-2/ and https://www.isuog.org/resource/updated-isuog-practice-guidelines-fetal-cardiac-screening.html. No thresholds are taken from these pages.

## Import workflow follow-up
- Upload and persisted records are normalized for viewer properties and backend-relative URLs; media returned during initial page loading is merged with newly uploaded assets. Generic MIME types are inferred from common image/video extensions.
- DICOM files appear in Images using a display-only PNG preview endpoint for supported single-frame monochrome DICOM; unsupported files show a preview-unavailable message. Originals remain unchanged. Display normalization is not diagnostic rendering.
- Fetal Echo image imports request research analysis immediately; a failed request reports that the upload succeeded but analysis failed. Selecting an image in the research tab retries if no analysis is saved.
- Verification: `node --test frontend/tests/mediaAssets.test.js` passed (2 tests). From backend, `/tmp/echo-ai-test-venv/bin/python -m unittest discover -s tests -v` passed (2 tests), covering upload, static retrieval, association, saved records, research analysis and a generated uncompressed DICOM preview. Frontend production build passed. Browser file-picker and browser-console verification were unavailable because the browser access host was unavailable.

## Patient/visit viewer consistency
- Images and videos now filter by the selected patient and visit, matching the research tab. Selecting an image and opening research carries that selection across. Empty visits explain how to import or select the original visit. No media records were reassigned.
- `node --test frontend/tests/mediaAssets.test.js`: 3 passed, including patient/visit isolation. Frontend production build passed; bundle-size warning remains.

## Montage processing follow-up
- Added OpenCV connected-component region heuristics, OCR using the local Tesseract executable, per-region pixel statistics and frontend crop/dot-plot display. OCR-printed cardiac axis is labelled unverified and distinct from a measurement.
- No model weights were found; neither CNN nor segmentation inference runs. The model remains explicitly unavailable. No dynamic physiology or anatomy is inferred from static pixels.
- Actual test on `backend/uploads/b24779c211ad4579af652b8294289b6e.jpeg`: nine candidate regions found; OCR extracted printed cardiac axis 46.6 degrees; none of the view labels was reliably recognized from this 446×448 JPEG. Original SHA-256 unchanged. Crops are heuristic and need review; other montage layouts are not validated.
- Backend isolated tests: 2 passed. Frontend build: passed with bundle-size warning. Full browser interaction not verified. Tesseract must be installed separately; OpenCV is in requirements. Restart backend after installing dependencies.
- Remaining: reliable view OCR on low-resolution images, region-specific clinician annotations, validated model loading and inference, clinical review and measured physiology, graph validation, independent verification of montage detection on diverse layouts. Nonzero fraction is not validated ultrasound signal coverage. This is not complete scientific cardiac analysis.

## Configured research inference and DICOM landmarks

Optional PyTorch inference supports the existing ViewClassifier and UNet architectures. Set ECHO_FETAL_CLASSIFIER_MANIFEST or ECHO_FETAL_SEGMENTATION_MANIFEST to a trusted local JSON file containing kind (classifier or segmentation), ordered classes, version, and a weights path relative to that manifest. Use checkpoints trained with the current pipeline's 256 × 256 grayscale min-max preprocessing. Restart and reanalyse stored images if changing models. No checkpoints are bundled. FetalCLIP uses a different architecture and FOCUS is a dataset, so neither can be loaded by this adapter directly.

DICOM spatial calibration is read from ultrasound regions with centimetre units on both axes. POST /api/fetal-ai/images/{id}/landmark-distance takes start and end pixel pairs from the original image and returns an unverified distance in millimetres when both landmarks belong to exactly one calibrated region. Analyse the image first. This endpoint does not persist a clinical measurement.

## Review and manual timing workflow

- Provision a separate high-entropy review token for each verified cardiologist. Set backend environment variable ECHO_FETAL_REVIEWERS to a JSON map from reviewer identifier to lowercase SHA-256 of that token. The existing demo login does not confer review privileges. Each draft or approval is recorded with reviewer, timestamp, source media, report, patient, visit and fetus number. The latest entry controls visibility in the matching report preview and printout. Saving a later draft withdraws the previous approval from the report. Fetus numbering is local to a saved examination.
- Videos for a selected fetal echo visit offer manual beat timing using the video timeline. AI Scientific Analysis includes manual Doppler RI and PI from a calibrated trace. Both require human verification and do not persist measurements automatically.
- Optional FetalCLIP comparison uses ECHO_FETAL_CLIP_MANIFEST. The local JSON contains config and weights paths relative to that file, version, and a prompts map from display label to text prompt. It reports cosine similarities. The published checkpoint was not installed or tested. The FOCUS dataset still needs a separately trained segmentation checkpoint.
- Isolated backend integration tests verify denied unauthenticated review, draft exclusion from the report, fetus mismatch rejection, approval, history, and generic resource isolation. Browser interaction, clinical validation, automated cine/Doppler tracking, structured clinician measurement persistence and longitudinal fetus identity remain outstanding.

## Executed research runs and independent tools

Model and evaluation files live in /Users/user/echo-ai-models. FetalCLIP is the official upstream ViT-L/14 checkpoint (release revision 2c02ad7b3eea314a328c5ebe5b81be4ef3a4d5db), SHA-256 90916caa408baf9374ee3f8c1533463331a4ace37a13e61385e782905b35c310. The published weights loaded strictly after stripping the DistributedDataParallel module prefix. Local inference on the public FOCUS testing/001.png took 5269 ms on CPU (excluding checkpoint load). The highest cosine similarity was Other or unrecognised at 0.2879, ahead of Aortic arch at 0.2422 and the correct Four-chamber view at 0.2314. These scores are prompt comparisons. Automatic identification remains disabled pending independent validation of each view. Attribution: BioMedIA-MBZUAI and Corniche Hospital, https://github.com/BioMedIA-MBZUAI/FetalCLIP, CC BY-NC 4.0. Optional activation requires ECHO_FETALCLIP_NONCOMMERCIAL_RESEARCH=1, FETALCLIP_MODEL_PATH, and the adjacent fetalclip-research.json or an explicit ECHO_FETAL_CLIP_MANIFEST.

FOCUS archive MD5 6dbe819b119b58765e71b83a2d3c871f was verified against Zenodo record 14597550, CC BY 4.0. The training script follows the publisher's 200/50/50 partitions and accepts an explicit patient CSV for additional cohorts. Per-image patient IDs were not independently recoverable from the archive. Runs on Apple MPS produced:

- focus-run, 4 epochs, cardiac/thoracic Dice 0.000/0.533, SHA-256 33c3cf9dba8ac30b6dea8f5fda04923d9ce4f181348302bd3d4cde8e9ff9607f.
- focus-weighted, 10 epochs, cardiac/thoracic Dice 0.137/0.454, IoU 0.075/0.302, area ratio MAE 0.303 over 50 test images, SHA-256 f3ec0f9b92a0700ac6c196b9fa63c490a7a224161338aa8381a3f4132d21e776. The checkpoint was selected by validation loss. It remains a poor research baseline. No clinical decision or report field uses its output.

Each directory contains evaluation.json, loss.png, comparison.png (original, reference, prediction), and a checksum manifest. Use ECHO_FETAL_FOCUS_MANIFEST for an explicit research run on a manually selected single four-chamber frame. The launch script uses the separate local model and API environments. The standard backend continues to run independently of PyTorch.

The MongoDB option uses ECHO_FETAL_MONGO_URI and an optional ECHO_FETAL_MONGO_DATABASE. Existing patients, visits, and reports remain in SQLite. The feature mirrors analysis snapshots to MongoDB and stores scoped fetus assignments, correction history, and authenticated contour measurements. Analysis snapshots can be rebuilt from the source images. An isolated MongoDB smoke run verified upload, analysis persistence, and that a measurement assigned to fetus B did not appear under fetus A after a correction. Mixed-patient use needs application-wide identity and access control. Use separate database names when using separate SQLite databases.

Manual measurements use calibrated regions to produce two-point distances, a three-landmark unsigned angle, and heart and thorax contours. DICOM cine uses frame metadata, explicit phase and beat marks, and seeded template matching. Manual spectral traces require DICOM axes in seconds and centimetres per second. Automatic modality and anatomy interpretation, clinical validation with actual cine and Doppler recordings, and device-specific structured measurement extraction are outstanding.

Reference equations require ECHO_FETAL_REFERENCE_CONFIG. Each entry maps a reference identifier to source, population, version, approved_by, units, gestational_days [min,max], method, optional input_ranges, and its coefficients. Coefficient polynomials use arrays of {coefficient, powers}, where powers maps named inputs to exponents and gestational_days is the saved examination age. normal and log-normal require center and scale. lms requires l, m, and s. The clinical team must supply the approved source, measurement definitions, inclusion ranges, units, exact coefficients and transforms, required biometric inputs, and published worked examples for verification. No clinical equation is shipped.

The final upload API run used the weighted checkpoint and the public FOCUS 001 image. Upload and analysis each returned HTTP 200, and a subsequent GET recovered the saved FetalCLIP scores and FOCUS overlay. The predicted masks did not support a cardiothoracic ratio for that case, so the API returned null. Evidence is in focus-model-api.json and focus-api-overlay.png in the model directory. The final eight backend tests, three frontend tests and production build passed. Browser control was unavailable.
