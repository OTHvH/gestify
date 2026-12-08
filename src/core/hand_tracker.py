"""Convert MediaPipe hand detections into mirrored desktop coordinates."""

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic_ns
from urllib.request import urlopen

import cv2
import mediapipe as mp


CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15),
    (15, 16), (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
)
MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/1/hand_landmarker.task")
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"


def _model_path() -> Path:
    """Cache only the public landmark detector and publish the file atomically."""
    path = Path.home() / ".config/gestify/models/hand_landmarker.task"
    if path.is_file() and sha256(path.read_bytes()).hexdigest() == MODEL_SHA256:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(MODEL_URL, timeout=15) as response:
        content = response.read(12 * 1024 * 1024 + 1)
    if sha256(content).hexdigest() != MODEL_SHA256:
        raise RuntimeError("Invalid MediaPipe hand model download.")
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)
    return path


class HandTracker:
    """Run the public landmark detector locally; gesture recognition is geometric."""

    def __init__(self):
        """Load the video-mode detector for up to two hands."""
        vision = mp.tasks.vision
        self._detector = vision.HandLandmarker.create_from_options(
            vision.HandLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=str(_model_path())),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=2,
            )
        )
        self._timestamp = -1

    def process(self, frame) -> list[dict]:
        """Detect hands in a selfie view and return normalized landmark dictionaries."""
        rgb = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        self._timestamp = max(self._timestamp + 1, monotonic_ns() // 1_000_000)
        result = self._detector.detect_for_video(image, self._timestamp)
        return [
            {
                "handedness": labels[0].category_name,
                "aspect": frame.shape[1] / frame.shape[0],
                "landmarks": [{"x": point.x, "y": point.y, "z": point.z} for point in points],
            }
            for labels, points in zip(result.handedness, result.hand_landmarks)
            if labels and len(points) == 21
        ]

    def draw_landmarks(self, frame, hands):
        """Return a mirrored preview with normalized skeletons drawn over it."""
        preview = cv2.flip(frame, 1)
        height, width = preview.shape[:2]
        for hand in hands:
            points = [(round(p["x"] * width), round(p["y"] * height)) for p in hand["landmarks"]]
            for start, end in CONNECTIONS:
                cv2.line(preview, points[start], points[end], (220, 235, 0), 2, cv2.LINE_AA)
            for point in points:
                cv2.circle(preview, point, 3, (150, 255, 0), -1, cv2.LINE_AA)
        return preview

    def close(self):
        """Release the MediaPipe graph."""
        self._detector.close()
