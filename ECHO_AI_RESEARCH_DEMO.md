# Echo AI fetal cardiac research demonstration

Open [Echo AI Images](http://localhost:3000/images), select the visit containing `fetal_echo_image.jpeg` (#4), and open **AI Scientific Analysis**. The walkthrough uses the existing research sample and does not require writing an annotation to it.

| Show | Reproduced result | Evidence |
| --- | --- | --- |
| Montage and panel selection | Nine panels. Panel 2 returns after reopening the image because its four-chamber view was explicitly confirmed. | Saved user view selection |
| Cardiac axis card | 46.6° with the source-printed 15°–55° interval. | OCR transcription from the image. The interval has no approved reference protocol in Echo AI. |
| Cardiothoracic area ratio card | 32.80% on Panel 2. The research masks contain 2,439 cardiac and 7,436 thoracic pixels. The FOCUS comparison has 50 held-out observations. | Unverified FOCUS v3 segmentation. The JPEG lacks physical calibration. |
| LV/RV and LA/RA cards | Both show their original source panel and the annotation tools. Automatic chamber measurements are withheld. | DPC class 0 covers 93.7% and the mask touches the panel boundary. |
| Dimension, valve and great-vessel cards | Manual calipers are visible. Physical measurements require appropriate calibrated data. | No evaluated landmark checkpoint is configured. |
| Research model evaluation | The pilot reports 44.0% best validation and 48.0% held-out file-slot accuracy. The FH-3K report lists 250 images, 198 distinct grayscale images, and 50 cross-view duplicate groups. | Imported pilot and archive audit. File-slot accuracy does not measure view recognition. |

FetalCLIP ran on all nine panels. Its first-ranked view for Panel 2 was aortic arch. The demo shows the saved explicit panel confirmation alongside that unverified prediction so viewers can see why view review matters.

For persistence, describe the isolated QA run separately. The API tests used synthetic contours and calipers, with a synthetic reviewer and calibrated metadata, and verified saved annotation coordinates, review history, fetus isolation and CSV export. These values were never attached to the demonstration JPEG. Clinical validation and the independent annotated data needed for chamber and landmark models remain pending.
