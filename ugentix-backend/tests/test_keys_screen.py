"""Keys pasted in the app: written in the one form the app can always read, and never at the cost of the others."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class KeysFileTests(unittest.TestCase):
    def test_saving_one_key_keeps_the_others_and_writes_plain_utf8(self):
        from app.main import _read_env_lines, _KEY_NAMES  # noqa: F401  (import proves the route module loads)
        tmp = tempfile.mkdtemp()
        old = os.getcwd()
        before = dict(os.environ)  # saving a key sets it in this process; a test must not leave it there
        try:
            os.chdir(tmp)
            Path(".env").write_text("GEMINI_API_KEY=old-gemini\nGROQ_API_KEY=keep-me\nSECRET_KEY=x\n",
                                    encoding="utf-8")
            from fastapi.testclient import TestClient
            from app.main import app
            client = TestClient(app)
            res = client.post("/api/engine/keys", json={"gemini": "new-gemini"})
            self.assertEqual(res.status_code, 200)
            text = Path(".env").read_text(encoding="utf-8")
            self.assertIn("GEMINI_API_KEY=new-gemini", text)
            self.assertIn("GROQ_API_KEY=keep-me", text)      # untouched keys survive a save
            self.assertNotIn("old-gemini", text)             # the key being replaced is not written twice
            self.assertNotIn("\ufeff", text)                 # no byte-order mark, ever
        finally:
            os.chdir(old)
            os.environ.clear()
            os.environ.update(before)


if __name__ == "__main__":
    unittest.main()
