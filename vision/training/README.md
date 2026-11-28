# Shelf vision training sources

These Python files reproduce the project-local Faster R-CNN shelf detector workflow. They contain no photos, labels, credentials or private paths.

## Prepare

1. Create a local Python environment under `D:\SalonOS\datasets\.venv-cv`.
2. Put the permitted Label Studio/exported data outside Git under `D:\SalonOS\datasets\`.
3. Run `prepare_dataset.py` to prepare the training and validation structure.

## Train and evaluate

- `train.py`: train the detector.
- `evaluate.py`: run validation and emit metrics.
- `summarize.py`: summarize recorded results.
- `review_report.py`: inspect validation review rows.
- `tv_frcnn.py`: Faster R-CNN model support.
- `detector_api.py`: detector process entry point.

Use `backend/scripts/vision_eval.py` for the application accuracy report.

## Weight placement

The 173,382,115-byte weight file is not tracked in Git.

- Expected demo location: `D:\SalonOS\datasets\shelf_v1\detector_v1\runs\baseline2\final.pt`
- SHA-256: `D581A61431D83E85828D2DE6B01AD4F3B6E6E474040681A6A28D57330FF23A6A`

If it is moved, set `VISION_CHECKPOINT` to the absolute `.pt` path. Set `VISION_PYTHON` and `VISION_DETECTOR_DIR` for the local runtime.

## Known limits

The measured result remains 73.1% of zones within +/-1 on 13 validation photos, below the 90% target. Training and validation frames are close, and three validation frames are near training frames. Do not tune from the validation photos or claim the target is met. The model detects generic units; a shelf zone supplies the product name.
