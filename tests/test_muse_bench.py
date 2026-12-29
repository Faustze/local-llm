import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import muse_api
from muse_coding import source_mapping


class MuseBenchmarkTests(unittest.TestCase):
    def test_measures_first_reasoning_content_and_final_usage(self):
        events = [
            {"choices": [{"delta": {"role": "assistant"}}]},
            {"choices": [{"delta": {"reasoning_content": "Check the fixture"}}]},
            {"choices": [{"delta": {"content": '{"answer": 17}'}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 64, "completion_tokens": 9,
                                     "completion_tokens_details": {"reasoning_tokens": 4},
                                     "prompt_tokens_details": {"cached_tokens": 31}}},
        ]
        stream = b"".join(b"data: " + json.dumps(event).encode() + b"\n\n" for event in events)
        opener = Mock()
        opener.open.return_value = io.BytesIO(stream + b"data: [DONE]\n")
        with patch.object(muse_api, "resources", return_value=(1500, 250000, 0, 0)):
            result, calls, content = muse_api.measure(opener, "http://127.0.0.1:18086/v1", {}, {"answer": 17})
        self.assertTrue(result["correct"])
        self.assertIsNotNone(result["ttft_s"])
        self.assertEqual(result["reasoning_tokens"], 4)
        self.assertEqual(result["cached_tokens"], 31)
        self.assertEqual(result["min_free_vram_mib"], 1500)
        self.assertEqual(calls, [])
        self.assertEqual(content, '{"answer": 17}')

    def test_unrelated_bad_request_is_not_context_rejection(self):
        url = "http://127.0.0.1:18086/v1"
        opener = Mock()
        with patch.object(muse_api, "resources", return_value=(1500, 250000, 0, 0)):
            for body, expected in [(b"invalid model", False), (b"context limit exceeded", True)]:
                opener.open.side_effect = HTTPError(url, 400, "Bad Request", {}, io.BytesIO(body))
                result, _, _ = muse_api.measure(opener, url, {}, {})
                self.assertEqual(result["context_rejected"], expected)
                self.assertEqual(result["error"], "http_400")

    def test_source_mapping_rejects_duplicate_and_unexpected_files(self):
        original = {"solution.py": ""}
        self.assertIsNone(source_mapping('{"solution.py": "", "solution.py": "other"}', original))
        self.assertIsNone(source_mapping('{"../solution.py": ""}', original))
        self.assertEqual(source_mapping('{"solution.py": "print(1)"}', original),
                         {"solution.py": "print(1)"})


if __name__ == "__main__":
    unittest.main()
