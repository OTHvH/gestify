"""Access a webcam through OpenCV."""

import cv2


class CameraCapture:
    """Own a camera until the context exits."""

    def __init__(self, device_index: int = 0):
        """Open a camera and request a moderate capture resolution."""
        self._device = cv2.VideoCapture(device_index, cv2.CAP_V4L2)
        if not self._device.isOpened():
            self.close()
            raise RuntimeError(f"Cannot open /dev/video{device_index}. Check permissions and other camera apps.")
        self._device.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
        self._device.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
        self._device.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    def read(self):
        """Return the next BGR frame or report a capture failure."""
        ok, frame = self._device.read()
        if not ok or frame is None:
            raise RuntimeError("The camera stopped delivering frames.")
        return frame

    def close(self):
        """Release the camera device."""
        self._device.release()

    def __enter__(self):
        """Return the open camera."""
        return self

    def __exit__(self, *exc):
        """Release the camera on all context exits."""
        self.close()
