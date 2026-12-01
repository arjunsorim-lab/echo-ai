# Echo AI research demonstration — 1 December 2026

This is separate from the production application, not a diagnostic model.
The FCU release (DOI 10.5281/zenodo.18757737, CC BY 4.0) includes 150 JPEGs across 30 sample folders. The provided pilot predicts numbered file slots 1–5, NOT verified anatomical views. The class names remain slot_1 through slot_5. Twenty folders train, five validate, five test; patient independence is unknown. Five CPU training epochs with randomly initialised ResNet18 produced 44% best validation slot accuracy and 48% held-out slot accuracy (12/25). Model is not eligible for anatomical inference. Images contain machine overlay text; the fixed central crop reduces headers but is not a guaranteed de-identification procedure. No source images are included.

Reproduce with Python and compatible torch, torchvision, numpy, Pillow:
python train_fcu_pilot.py /path/to/extracted/fcu-data --output pilot --epochs 5

The saved pilot checkpoint uses half-precision floating-point tensors for storage; load the state_dict into the same ResNet18 architecture for research replication only. The recorded metrics were measured before conversion to half precision. Do not install into Echo AI's automatic medical measurement pipeline.

The public FH-3K V1 release was downloaded from the authors' GitHub release and both archive SHA-256 values matched the official release metadata. The independent archive audit found 250 images but 198 distinct grayscale images, 250 annotation JSON files but 50 distinct JSON files, PA and AA polygon labels only, and 50 cross-view duplicate groups shared by the 4CH and LVOT image folders. This is not a suitable four-class chamber or landmark training set in its released form. The audit does not evaluate the unreleased full dataset. No FH-3K models were trained.

The existing FOCUS v3 and the seven Echo AI graphs remain untouched. Chamber segmentation and measurement landmark models still need appropriate, verified expert labels and evaluation. Do not use synthetic or unreviewed values as clinical measurements.
