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
