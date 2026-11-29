"""Safety checks for the standalone home startup path; no Docker daemon required."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("home_preflight", ROOT / "scripts/home_preflight.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


class PreflightTests(unittest.TestCase):
    def setUp(self):
        # API test fixtures also set database variables; keep host tests independent.
        environment = patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.config = {
            "OMNI_MEDIA_DIRECTORY": str(self.directory),
            "OMNI_MEDIA_ID": str(uuid4()),
            "OMNI_MIN_FREE_BYTES": "1",
        }

    def initialize(self):
        return module.validate_media(self.config, initialize=True)

    def test_missing_directory_is_not_created(self):
        missing = self.directory / "absent" / "media"
        self.config["OMNI_MEDIA_DIRECTORY"] = str(missing)
        with self.assertRaises(module.PreflightError):
            self.initialize()
        self.assertFalse(missing.exists())

    def test_missing_marker_needs_explicit_initialization(self):
        with self.assertRaisesRegex(module.PreflightError, "marker is missing"):
            module.validate_media(self.config)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.initialize()
        self.assertEqual(module.validate_media(self.config), self.directory.resolve())
        self.assertEqual([p.name for p in self.directory.iterdir()], [module.MARKER_NAME])

    def test_wrong_identity_is_never_overwritten(self):
        self.initialize()
        marker = self.directory / module.MARKER_NAME
        original = marker.read_bytes()
        self.config["OMNI_MEDIA_ID"] = str(uuid4())
        with self.assertRaisesRegex(module.PreflightError, "identity mismatch"):
            self.initialize()
        self.assertEqual(marker.read_bytes(), original)

    def test_unmounted_external_disk_refused_before_marker_creation(self):
        self.config["OMNI_MEDIA_MOUNTPOINT"] = str(self.directory)
        with patch.object(Path, "is_mount", return_value=False):
            with self.assertRaisesRegex(module.PreflightError, "not mounted"):
                self.initialize()
        self.assertFalse((self.directory / module.MARKER_NAME).exists())

    def test_disk_reserve_is_enforced(self):
        self.initialize()
        with patch.object(module.shutil, "disk_usage", return_value=type("Usage", (), {"free": 0})()):
            with self.assertRaisesRegex(module.PreflightError, "free-space reserve"):
                module.validate_media(self.config)

    def test_symlink_marker_is_not_followed(self):
        target = self.directory / "another-file"
        target.write_text(json.dumps({"schema_version": 1, "media_id": self.config["OMNI_MEDIA_ID"]}))
        (self.directory / module.MARKER_NAME).symlink_to(target)
        with self.assertRaisesRegex(module.PreflightError, "symlink"):
            module.validate_media(self.config)

    def test_env_parser_does_not_execute_or_expand_values(self):
        env = self.directory / "home.env"
        env.write_text('OMNI_MEDIA_DIRECTORY="/a path/media"\nREDIS_PASSWORD=abc_123\n')
        self.assertEqual(module.read_env(env)["OMNI_MEDIA_DIRECTORY"], "/a path/media")
        env.write_text('REDIS_PASSWORD=$(touch /tmp/not-allowed)\n')
        with self.assertRaises(module.PreflightError):
            module.read_env(env)

    def test_template_placeholders_fail_closed(self):
        config = module.read_env(ROOT / ".env.home.example")
        with self.assertRaisesRegex(module.PreflightError, "non-placeholder"):
            module.validate_config(config)

    def test_duplicate_env_key_is_rejected(self):
        env = self.directory / "home.env"
        env.write_text('REDIS_PASSWORD=first\nREDIS_PASSWORD=second\n')
        with self.assertRaisesRegex(module.PreflightError, "Duplicate"):
            module.read_env(env)

    def test_ambiguous_unquoted_hash_is_rejected(self):
        env = self.directory / "home.env"
        env.write_text('POSTGRES_PASSWORD=long-password-with-a#suffix\n')
        with self.assertRaisesRegex(module.PreflightError, "Quote values"):
            module.read_env(env)
        env.write_text('POSTGRES_PASSWORD="long-password-with-a#suffix"\n')
        self.assertEqual(module.read_env(env)["POSTGRES_PASSWORD"], "long-password-with-a#suffix")

    def test_mountpoint_cannot_authorize_a_directory_elsewhere(self):
        self.initialize()
        unrelated = self.directory / "unrelated"
        unrelated.mkdir()
        self.config["OMNI_MEDIA_MOUNTPOINT"] = str(unrelated)
        with patch.object(Path, "is_mount", return_value=True):
            with self.assertRaisesRegex(module.PreflightError, "outside"):
                module.validate_media(self.config)

    def test_public_origin_cannot_be_localhost_or_include_path(self):
        for value in ("http://localhost:8080", "https://localhost", "https://memory.tail.ts.net/api"):
            with self.subTest(value=value):
                with self.assertRaises(module.PreflightError):
                    module.https_url({"ORIGIN": value}, "ORIGIN", origin_only=True)

    def test_refused_preflight_never_invokes_docker(self):
        startup_spec = importlib.util.spec_from_file_location("home_up", ROOT / "scripts/home_up.py")
        startup = importlib.util.module_from_spec(startup_spec)
        startup_spec.loader.exec_module(startup)
        with patch.object(sys, "argv", ["home_up.py", "--env-file", str(self.directory / "missing")]):
            with patch.object(startup.subprocess, "run") as run:
                self.assertEqual(startup.main(), 1)
                run.assert_not_called()


class ConfigFileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.file = self.directory / "omnimemory.yaml"

    def test_the_settings_file_must_exist(self):
        with self.assertRaisesRegex(module.PreflightError, "omnimemory.example.yaml"):
            module.validate_config_file({"OMNI_CONFIG_FILE": str(self.file)})
        self.file.write_text("vlm:\n  provider: gemini\n")
        self.assertEqual(module.validate_config_file({"OMNI_CONFIG_FILE": str(self.file)}), self.file)

    def test_a_relative_path_is_resolved_from_the_repository(self):
        self.assertEqual(module.validate_config_file({"OMNI_CONFIG_FILE": "./omnimemory.example.yaml"}),
                         ROOT / "omnimemory.example.yaml")

    def test_settings_the_home_runtime_ignores_are_refused(self):
        self.file.write_text("{}\n")
        config = {"OMNI_CONFIG_FILE": str(self.file), "MCP_ENABLED": "true", "GEMINI_MODEL": "x"}
        with self.assertRaisesRegex(module.PreflightError, "GEMINI_MODEL, MCP_ENABLED.*omnimemory.yaml"):
            module.validate_config_file(config)

    def test_the_template_only_uses_keys_the_home_runtime_reads(self):
        config = module.read_env(ROOT / ".env.home.example")
        config["OMNI_CONFIG_FILE"] = str(ROOT / "omnimemory.example.yaml")
        module.validate_config_file(config)


if __name__ == "__main__":
    unittest.main()
