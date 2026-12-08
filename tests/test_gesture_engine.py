"""Verify that overlapping endpoint poses do not fire the wrong actions."""

import json
import unittest
from math import cos, radians, sin
from pathlib import Path

from core.gesture_engine import GestureEngine


DEFINITIONS = json.loads((Path(__file__).resolve().parents[1] / "data/default_gestures.json").read_text())


def hand(fingers: int, side="Right", *, x=0.5, thumb_open=False, rotation=0, pinch=False):
    """Build deterministic landmarks for the requested finger state and orientation."""
    points = [(0.0, 0.0), (-0.025, -0.02), (-0.045, -0.035),
              (-0.055, -0.052), (-0.15 if thumb_open else -0.01, -0.065)]
    for finger, base_x in enumerate((-0.04, -0.01, 0.02, 0.05)):
        if finger < fingers:
            points.extend((base_x, y) for y in (-0.10, -0.145, -0.18, -0.21))
        else:
            points.extend((base_x, y) for y in (-0.10, -0.13, -0.104, -0.085))
    if pinch:
        points[4] = (points[8][0] - 0.01, points[8][1])
    angle = radians(rotation)
    return {
        "handedness": side,
        "landmarks": [
            {"x": x + px * cos(angle) - py * sin(angle),
             "y": 0.58 + px * sin(angle) + py * cos(angle), "z": 0.0}
            for px, py in points
        ],
    }


class GestureEngineTests(unittest.TestCase):
    """Replay gestures at camera cadence and assert their exact one-shot output."""

    def setUp(self):
        """Create a fresh recognizer and simulated monotonic clock."""
        self.engine = GestureEngine(DEFINITIONS)
        self.now = 0

    def feed(self, hands, count=10):
        """Repeat a frame at 30Hz and collect fired gestures."""
        result = []
        for _ in range(count):
            result.extend(self.engine.feed_frame(hands, self.now))
            self.now += 33
        return result

    def test_workspace_poses_and_diagonals_do_not_overlap(self):
        """Classify each raised-finger count and both diagonal directions independently."""
        for count in range(1, 5):
            self.assertEqual(self.feed([hand(count)], 45), [f"workspace {count}"])
        self.assertEqual(self.feed([hand(1, rotation=-48)]), ["window top left"])
        self.assertEqual(self.feed([hand(1, rotation=-133)]), ["window bottom left"])

    def test_swipes_require_movement_and_correct_hand(self):
        """Stationary or wrong-handed open palms never switch workspace."""
        self.assertEqual(self.feed([hand(4, thumb_open=True)], 22), [])
        for side, direction, expected in (("Right", 1, "next workspace"), ("Left", -1, "last workspace")):
            self.feed([], 2)
            actual = []
            for step in range(15):
                actual.extend(self.feed([hand(4, side, x=0.5 + direction * min(step, 8) * 0.028, thumb_open=True)], 1))
            self.assertEqual(actual, [expected])
        self.feed([], 2)
        results = []
        for step in range(15):
            results.extend(self.feed([hand(4, "Left", x=0.5 + min(step, 8) * 0.028, thumb_open=True)], 1))
        self.assertEqual(results, [])

    def test_size_changes_require_transitions_and_two_fists_take_priority(self):
        """Use transitions for resize and both hands for minimizing windows."""
        self.assertEqual(self.feed([hand(0)]), [])
        self.assertEqual(self.feed([hand(4, thumb_open=True)], 15), ["window bigger"])
        self.assertEqual(self.feed([hand(0)], 15), ["window smaller"])
        self.feed([hand(4, thumb_open=True)], 15)
        self.assertEqual(self.feed([hand(0), hand(0, "Left")], 24), ["hide windows"])

    def test_pinches_never_dispatch_one_shot_actions(self):
        """Leave pinch handling to the real-time cursor path."""
        self.assertEqual(self.feed([hand(1, pinch=True)]), [])

    def test_confirmation_grace_and_callback(self):
        """Allow one weak frame among five and pass the confirmation time to listeners."""
        callback_results = []
        self.engine.set_callback(lambda *result: callback_results.append(result))
        predictions = iter([0.89, 0.61, 0.9, 0.9, 0.9])
        self.engine._classify = lambda hands, now: ("workspace 1", next(predictions))
        self.assertEqual(self.feed([hand(1)], 4), [])
        self.assertEqual(self.feed([hand(1)], 1), ["workspace 1"])
        name, confidence, now = callback_results[0]
        self.assertEqual((name, now), ("workspace 1", 132))
        self.assertAlmostEqual(confidence, 0.84)
