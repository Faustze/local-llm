from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtimes/home"))
import ai


class HomeAITests(unittest.TestCase):
    def test_busy_or_unknown_refuses_stop(self):
        with patch.object(ai, "idle", return_value=False), patch.object(ai, "systemctl") as ctl:
            with self.assertRaises(RuntimeError):
                ai.stop("muse")
            ctl.assert_not_called()

    def test_strata_requires_empty_queue_and_idle_slots(self):
        metrics = {"live": {"state": "idle", "queued": 0, "running": 0}}
        with patch.object(ai, "api", side_effect=[metrics, [{"is_processing": False}]]):
            self.assertTrue(ai.idle("qwen"))
        with patch.object(ai, "api", side_effect=[metrics, [{"is_processing": True}]]):
            self.assertFalse(ai.idle("qwen"))

    def test_start_and_repeated_start(self):
        ctl = Mock()
        with patch.object(ai, "state", return_value="active"), patch.object(ai, "ready", return_value=True):
            with patch.object(ai, "systemctl", ctl):
                ai.start("qwen")
        ctl.assert_called_once_with("start", "--no-block", ai.UNITS["qwen"])

    def test_stopped_unit_is_verified(self):
        with patch.object(ai, "idle", return_value=True), patch.object(ai, "state", return_value="inactive"):
            with patch.object(ai, "systemctl") as ctl:
                ai.stop("qwen")
        ctl.assert_called_once_with("stop", ai.UNITS["qwen"])
