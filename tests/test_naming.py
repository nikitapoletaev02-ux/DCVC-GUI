import tempfile
import unittest
from pathlib import Path

from app.engine.naming import output_path_for


class OutputNamingTests(unittest.TestCase):
    def test_output_names_are_non_destructive_and_unique(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "clip.mp4"
            source.write_bytes(b"original")
            first = output_path_for(source, 32)
            self.assertEqual(first.name, "clip_DCVC-RT_QP32.mkv")
            first.write_bytes(b"first encode")
            second = output_path_for(source, 32)
            self.assertEqual(second.name, "clip_DCVC-RT_QP32_001.mkv")
            self.assertEqual(source.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
