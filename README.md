# Robotics Detection Model v5.2

For Stretch 4, see [Dashboard 2 setup](dashboard2/README.md#install-and-start), [robot updates](dashboard2/README.md#update-an-existing-robot), [dependencies](dashboard2/DEPENDENCIES.md) and [laptop simulation](dashboard2/README.md#preview-connected-controls-on-a-laptop).

Run the detector:

```bash
bash setup_and_run.sh
```

Choose a camera (replace `1` with `0`, `1`, or `2`):

```bash
bash setup_and_run.sh --camera 1 --recognition both
```

Review saved detections:

```bash
bash setup_and_run.sh --review
```

Major folders:

- `captures/` — saved detections and clean object crops
- `models/` — downloaded model weights
- `references/` — reviewed learning references
