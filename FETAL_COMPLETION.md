# Fetal analysis completion

- [ ] Chamber contour drawing, editing and saving
- [ ] Persistent anatomical panel review
- [ ] Measurement-specific approval and audit history
- [ ] Pandas dataset generation and CSV export
- [ ] Seven scientific graph components
- [ ] Backend and frontend integration
- [ ] End-to-end browser testing
- [ ] Regression tests and production build

Clinical validation and approved reference protocols are separate from software implementation.

## Verification and dependencies

- Chamber point movement implemented; calculation and authenticated save tested with isolated mocks. Browser interaction, retrieval and live storage have not been verified.
- Five focused backend tests passed; frontend production build passed. These do not establish complete regression or browser coverage.
- The running research backend has no ECHO_FETAL_MONGO_URI or ECHO_FETAL_REVIEWERS configured. Live fetus-linked storage and authorized review cannot be verified until those are provisioned. The reference configuration is also absent.
- Panel-specific review persistence, measurement-level approval, complete dataset integration and remaining graph components still require implementation; their absence is not caused by the missing configuration.

## Measurement evidence and protocol checks

- Calibrated landmarks and chamber contours can be saved for the assigned fetus and reviewed individually. Coordinate corrections are recalculated by the original measurement endpoint and linked to the previous record. Superseded records cannot receive another decision.
- A generic unsigned landmark angle cannot be approved as a clinical cardiac axis. Protocol-bound reference configurations require matching measurement name, anatomical view, phase and method in addition to the existing unit and gestational range checks.
- Verification for this change: 14 fetal backend tests passed and the frontend production build passed. Live reviewer storage and browser review were not exercised.
- Open software work: extend individual review to paired contours, cine and Doppler; connect approved measurement history to reports, exports and comparable longitudinal graphs.
- Clinical dependencies: a signed measurement protocol and reference configuration, reviewer/storage provisioning, and representative expert-annotated acquisitions with repeat measurements for clinical validation.

## Remaining engineering fixes (2026-11-30)

- **Panel-cropped landmark inference**: `predict_landmarks` in `backend/fetal_ai/routes.py` now crops the selected montage panel (`panel['bounds']`) before calling `predict_endpoints` and restores predicted coordinates to original image coordinates.
- **Strengthened landmark evaluation gates**: `evaluate_landmarks.py` records `dataset_sha256` from `dataset.json`/`labels.json`, and `landmark_inference.py` enforces `min_patients` (>= 5), verified `dataset_sha256` provenance, per-landmark coverage (`min_landmark_count`), and `max_mean_error` thresholds.
- **Manual-only landmark training exports**: `export_landmark_labels` in `backend/fetal_ai/routes.py` excludes uncorrected model predictions (`model_version`, `checkpoint_sha256`, `research_candidate`, `Model-generated candidate`, or non-manual `source`).
- **Save exact reviewed landmark prediction**: `LandmarkDistance` and `measure_landmarks` in `backend/fetal_ai/routes.py` accept `model_version` and `checkpoint_sha256`, and `FetalLandmarks.jsx` passes them to `measureFetalLandmarks` instead of rerunning `predict(true)`.
- **Independent DPC class mapping verification**: `evaluate_chambers.py` adds `verify_dpc_class_mapping` and `--dpc-mapping-manifest` to require `verified_by`, matching `checkpoint_sha256`, and explicit channel mapping before using a DPC checkpoint as a baseline.
- **Reusable dataset comparison interface**: Added `backend/fetal_ai/dataset_comparison.py` (`compare_datasets`) covering `chamber_ratios`, `ventricular_dimensions`, `valve_diameters`, and `vessel_diameters`, verified with `tests/test_dataset_comparison.py` (2 passed).
- **Browser verification (Graphs & FOCUS v3)**: Blocked because Chrome DevTools MCP could not connect (`DevToolsActivePort` not found; remote debugging not enabled in Chrome).
