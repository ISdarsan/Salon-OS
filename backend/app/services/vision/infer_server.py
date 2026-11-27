"""Detector process (runs under the interpreter that has torch; NOT imported by the API).

    python infer_server.py --detector-dir <phase11 folder> --checkpoint <weights.pt>

Protocol: one JSON object per line on stdin ({"path": "..."}), one JSON line back on stdout
({"width", "height", "detections": [[x0, y0, x1, y1, score], ...]} or {"error": "<class>"}). The first line out is
{"ready": true}. Only product boxes are produced: there is no face, emotion or demographic model here.
"""

import argparse
import json
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--detector-dir", required=True)
    parser.add_argument("--checkpoint", required=True)
    args = parser.parse_args()
    sys.path.insert(0, args.detector_dir)
    from PIL import Image
    from tv_frcnn import TorchvisionFasterRCNN  # type: ignore[import-not-found]

    detector = TorchvisionFasterRCNN(args.checkpoint, device="cpu")
    sys.stdout.write(json.dumps({"ready": True}) + "\n")
    sys.stdout.flush()
    for line in sys.stdin:
        try:
            with Image.open(json.loads(line)["path"]) as opened:
                rgb = opened.convert("RGB")
                found = detector.detect(rgb, score_threshold=0.05)
                reply = {
                    "width": rgb.width,
                    "height": rgb.height,
                    "detections": [[d.x0, d.y0, d.x1, d.y1, d.score] for d in found],
                }
        except Exception as error:  # report the class only; the parent decides what to do
            reply = {"error": type(error).__name__}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
