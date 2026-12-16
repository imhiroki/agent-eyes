"""Verify package startup without binding a port or starting a worker."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class PackageTests(unittest.TestCase):
    def test_startup_settings(self):
        legacy_prefix = "AGENT" + "WALL"
        cases = [
            ({}, "en", 8765),
            ({f"{legacy_prefix}_LANG": "ja", f"{legacy_prefix}_PORT": "9999"}, "en", 8765),
            ({f"{legacy_prefix}_LANG": "en", "AGENT_EYES_LANG": "ja",
              "AGENT_EYES_PORT": "8766"}, "ja", 8766),
            ({f"{legacy_prefix}_LANG": "ja", "AGENT_EYES_LANG": "en"}, "en", 8765),
        ]
        script = """
import runpy
from unittest.mock import patch
from agent_eyes.strings import LANG
with patch("http.server.ThreadingHTTPServer") as server:
    runpy.run_module("agent_eyes.server", run_name="__main__")
    server.return_value.serve_forever.assert_called_once_with()
    host, port = server.call_args.args[0]
    print(LANG, host, port)
"""
        with tempfile.TemporaryDirectory() as home:
            for settings, language, port in cases:
                with self.subTest(settings=settings):
                    env = {"HOME": home, "PATH": os.defpath, **settings}
                    result = subprocess.check_output(
                        [sys.executable, "-B", "-c", script], env=env,
                        cwd=Path(__file__).resolve().parent, text=True, timeout=10)
                    self.assertEqual(result.strip(), f"{language} 127.0.0.1 {port}")
