# FOCUS chamber review and training

## Cardiologist review

Open **Images & DICOM → AI Scientific Analysis → FOCUS chamber annotation batch**. Enter the provisioned FOCUS reviewer credential and click **Open batch**. The first group contains training images 001–010. The batch is independent of the selected patient or visit.

1. Confirm a complete, interpretable four-chamber view. If you cannot reliably identify all four chambers or see the full boundaries, enter the reason and select **Reject source image**.
2. Choose **Left ventricle**, **Right ventricle**, **Left atrium**, and **Right atrium** in turn. Click around each chamber boundary using the tracing convention agreed for this dataset. Click a numbered point and then the image to move that point. Use **Undo last point** or **Clear boundary** to correct mistakes.
3. Record cardiac phase only if you can establish it. Confirm the view, enter an annotation reason, and select **Save chamber mask for review**.
4. Compare the coloured mask with the source. Check chamber identities, complete boundaries, absence of overlapping traces, and the background assignment. Enter an approval or rejection reason. Choose **Approve for research training** only after checking the displayed mask. Corrections create a new pending revision. Older decisions remain in **Annotation and review history**.
5. Use **Next image**. The menu shows saved status. The initial ten scans are a review pilot.

## Local setup and patient grouping

The research launcher already sets `ECHO_FOCUS_DATASET_ARCHIVE` to `~/echo-ai-models/FOCUS-dataset.zip`. The extracted copy is under `~/echo-ai-models/FOCUS-dataset/`. The authenticated batch uses the original archive directly and stores review history in `~/echo-ai-models/focus-chamber-review.sqlite3`. Keep a backup of that local review database.

If the deployment already provisions a cardiologist credential through `ECHO_FETAL_REVIEWERS`, use it. Otherwise, an authorised local operator can start the backend with a named reviewer and a strong agreed credential. This command reads the credential without echoing it and passes only its SHA-256 digest to the app. If a backend is already listening on 8002, stop that local instance first.

```sh
cd ~/Documents/echo-ai/backend
export ECHO_FETAL_REVIEWERS="$(python3 -c 'import getpass, hashlib, json; name=input("Reviewer name: ").strip(); token=getpass.getpass("Reviewer credential: "); assert name and len(token) >= 20, "Enter a named reviewer and a strong credential with at least 20 characters"; print(json.dumps({name: hashlib.sha256(token.encode()).hexdigest()}))')"
[ -n "$ECHO_FETAL_REVIEWERS" ] && ./run-fetal-research.sh --noncommercial-research
```

The archive contains no patient linkage file. The study data custodian must supply an authorised table joining archive paths to stable pseudonymous patient groups, including images from the same patient across folders. The same patient must receive the same group everywhere. Folder membership and numbered filenames provide no patient evidence. Ask the custodian to record how the grouping was verified.

Start from `~/echo-ai-models/focus-patient-groups.template.json`. Fill in `verified_by`, `evidence_reference` and the path-to-group mapping in `groups` from the custodian's records. Keep the real mapping local and save it as `~/echo-ai-models/focus-patient-groups.json`. The app reads this file when listing or exporting scans. Once grouping is available, **Export approved image/mask pairs** downloads the existing training ZIP with image/mask pairs, reviewer and source metadata, and the verified group for each eligible image.

## Colab training and evaluation

Open [the Colab notebook](backend/research/echo_ai_chamber_training_colab.ipynb). It explains the PyTorch Dataset, DataLoader, image and mask tensors, normalisation, U-Net, forward propagation, cross-entropy, Dice loss, backpropagation, and Adam/AdamW.

Use the code-only bundle `~/echo-ai-models/echo-ai-chamber-colab-code.zip`, the approved export `focus-chamber-annotations.zip`, and your reviewed `chamber-acceptance-protocol.json`. The notebook prints the dataset SHA-256 and test split size before training. The protocol must use that hash, a named reviewer, a held-out patient minimum of at least ten, and predeclared Dice thresholds keyed by **Left ventricle**, **Right ventricle**, **Left atrium**, and **Right atrium**. With the default split, 64 distinct patient groups are needed to put ten in the test partition. The actual acceptable size and thresholds are study decisions.

Training writes the best validation checkpoint, loss history and plot. Held-out evaluation writes a confusion matrix, chamber Dice and IoU, and three-panel comparisons showing the original, reviewed mask and predicted mask. If the report marks the run eligible, keep the downloaded checkpoint, manifest, split metadata and evaluation report in their original relative locations. Set `ECHO_FETAL_CHAMBER_MODEL_MANIFEST` to the absolute path of the unpacked `model-manifest.json`, then restart the existing research launcher. The inference adapter rechecks the evaluated run and applies the existing mask quality criteria.
