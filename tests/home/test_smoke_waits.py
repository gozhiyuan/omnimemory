"""Readiness checks in the Compose smoke test retry while a restarting gateway drops connections.

Seen in CI: right after the backup step restarted the API, a request raised
ConnectionResetError (not URLError) and ended the run instead of being retried.
"""

import importlib.util
from http.client import RemoteDisconnected
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest


if importlib.util.find_spec("cryptography") is None or importlib.util.find_spec("jwt") is None:
    # The plain host-test job has no third-party packages; the smoke job runs this.
    raise unittest.SkipTest("needs PyJWT[crypto], installed by the home-stack-smoke job")

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("smoke_compose", ROOT / "tests/home/smoke_compose.py")
smoke = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = smoke
spec.loader.exec_module(smoke)


def project_raising(error):
    def api(*args, **kwargs):
        raise error
    return SimpleNamespace(api=api)


class ReadinessTests(unittest.TestCase):
    def test_dropped_connections_mean_not_ready_yet(self):
        for error in (ConnectionResetError(104, "Connection reset by peer"),
                      RemoteDisconnected("Remote end closed connection without response"),
                      ConnectionRefusedError(111, "Connection refused")):
            with self.subTest(error=type(error).__name__):
                self.assertFalse(smoke._gateway_responds(project_raising(error), "owner"))

    def test_other_errors_still_fail_the_run(self):
        with self.assertRaises(KeyError):
            smoke._gateway_responds(project_raising(KeyError("bug")), "owner")


if __name__ == "__main__":
    unittest.main()
