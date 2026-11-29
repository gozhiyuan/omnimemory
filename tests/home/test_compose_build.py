"""The shared API image is built by exactly one service.

When every API service declared the same `build`, Compose built the image five
times in parallel and the exports collided ("image ... already exists", exit 17),
so `omni home up` failed on a fresh machine.
"""

import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
API_IMAGE = "omnimemory-home-api:local"


def resolved_services() -> dict:
    result = subprocess.run(
        ["docker", "compose", "--env-file", str(ROOT / ".env.home.example"), "-f", str(ROOT / "compose.home.yml"),
         "--profile", "ops", "config", "--format", "json"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)["services"]


@unittest.skipUnless(shutil.which("docker"), "Docker Compose is required")
class ComposeBuildTests(unittest.TestCase):
    def test_the_api_image_is_built_once(self):
        services = resolved_services()
        users = sorted(name for name, service in services.items() if service.get("image") == API_IMAGE)
        builders = sorted(name for name in users if services[name].get("build"))
        self.assertEqual(builders, ["migrate"], f"services building {API_IMAGE}: {builders}")
        self.assertEqual(users, ["api", "backup", "beat", "migrate", "storage-init", "worker"])

    def test_services_reusing_the_image_never_pull_it(self):
        services = resolved_services()
        for name in ("api", "worker", "beat", "backup", "storage-init"):
            self.assertEqual(services[name].get("pull_policy"), "never", name)

    def test_openclaw_routes_and_sync_are_disabled_in_the_home_profile(self):
        services = resolved_services()
        for name in ("api", "worker", "beat"):
            env = services[name]["environment"]
            self.assertEqual(env["OPENCLAW_ENABLED"], "false", name)
            self.assertEqual(env["OPENCLAW_SYNC_MEMORY"], "false", name)


if __name__ == "__main__":
    unittest.main()
