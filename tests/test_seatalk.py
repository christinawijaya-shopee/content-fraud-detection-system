import tempfile
import unittest
from pathlib import Path

from cfd import seatalk


class SeatalkTests(unittest.TestCase):
    def test_load_env_parses_file_and_ignores_comments(self):
        p = Path(tempfile.mkdtemp()) / ".env"
        p.write_text("# c\nSEATALK_WEBHOOK_URL=https://openapi.seatalk.io/webhook/group/x\n\nOTHER=1\n", encoding="utf-8")
        env = seatalk.load_env(p)
        self.assertEqual(env["SEATALK_WEBHOOK_URL"], "https://openapi.seatalk.io/webhook/group/x")

    def test_refuses_non_seatalk_url_without_any_network_call(self):
        with self.assertRaises(ValueError):
            seatalk.send_text("https://example.com/hook", "hi")


if __name__ == "__main__":
    unittest.main()
