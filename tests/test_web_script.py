import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "web" / "index.html"


class WebScriptTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_page_script_parses(self):
        """A syntax error in the inline script leaves the dashboard stuck on 'Loading...'."""
        html = INDEX.read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        self.assertTrue(scripts)
        for i, code in enumerate(scripts):
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / f"s{i}.js"
                f.write_text(code, encoding="utf-8")
                r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
