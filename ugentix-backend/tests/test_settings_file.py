"""The settings file is written by hand on Windows: the app must read it, never die on it."""
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class SettingsFileTests(unittest.TestCase):
    def load(self, blob: bytes):
        """Load app.config in a throwaway working directory holding this exact settings file."""
        old = os.getcwd()
        tmp = tempfile.mkdtemp()
        Path(tmp, ".env").write_bytes(blob)
        for key in ("GEMINI_API_KEY", "TAVILY_API_KEY", "DATABASE_URL"):
            os.environ.pop(key, None)
        try:
            os.chdir(tmp)
            import app.config as cfg
            importlib.reload(cfg)
            return os.environ.get("GEMINI_API_KEY"), os.environ.get("TAVILY_API_KEY")
        finally:
            os.chdir(old)

    def test_utf16_from_notepad(self):
        self.assertEqual(self.load("GEMINI_API_KEY=AIza1\nTAVILY_API_KEY=tvly1\n".encode("utf-16")),
                         ("AIza1", "tvly1"))

    def test_byte_order_mark(self):
        self.assertEqual(self.load(b"\xef\xbb\xbfGEMINI_API_KEY=AIza2\nTAVILY_API_KEY=tvly2\n"),
                         ("AIza2", "tvly2"))

    def test_quotes_and_trailing_spaces(self):
        self.assertEqual(self.load(b'GEMINI_API_KEY="AIza3"   \nTAVILY_API_KEY = \'tvly3\' \n'),
                         ("AIza3", "tvly3"))

    def test_a_value_followed_by_a_comment(self):
        self.assertEqual(self.load(b"GEMINI_API_KEY=AIza4\nTAVILY_API_KEY=tvly4  # added tonight\n"),
                         ("AIza4", "tvly4"))

    def test_a_broken_tavily_key_is_not_fatal(self):
        # The app must start: the market section is what says the key is wrong, not the launcher.
        gemini, tavily = self.load(b"GEMINI_API_KEY=AIza5\nTAVILY_API_KEY=\n")
        self.assertEqual(gemini, "AIza5")
        self.assertEqual(tavily, "")


if __name__ == "__main__":
    unittest.main()
