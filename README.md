# Robotics Detection Model v5.2

For the Stretch 4 dashboard, see [Dashboard 2 setup and robot commands](dashboard2/README.md).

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
