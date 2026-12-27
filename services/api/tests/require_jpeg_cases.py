"""CI-only pytest plugin for the synthetic JPEG ingest/reprocess regression."""

import pytest

MODULE = "tests/test_exif_pairing_event_time.py::"
# Keep this list independent of collection so a removed parameter cannot go unnoticed.
REQUIRED = {
    f"test_capture_time_is_the_same_on_ingest_and_reprocess[{case}-{gps}]"
    for case in (
        "original-pair",
        "mismatched-generic-offset-home-zone",
        "mismatched-generic-offset-pixel-name",
        "original-offset-beside-generic-date",
        "generic-pair",
    )
    for gps in ("no-gps", "unknown-gps")
} | {
    "test_original_pair_beats_provider_and_container_times[upload]",
    "test_original_pair_beats_provider_and_container_times[google_photos]",
    "test_reprocess_replaces_a_cached_mispaired_result",
}


def pytest_configure(config):
    config.pluginmanager.register(JpegCases())


class JpegCases:
    def __init__(self):
        self.passed = set()
        self.skipped = set()

    def pytest_runtest_logreport(self, report):
        if not report.nodeid.startswith(MODULE):
            return
        case = report.nodeid.removeprefix(MODULE)
        if report.skipped:
            self.skipped.add(case)
        elif report.when == "call" and report.passed:
            self.passed.add(case)

    def pytest_sessionfinish(self, exitstatus):
        incomplete = (REQUIRED - self.passed) | self.skipped
        if exitstatus == pytest.ExitCode.OK and incomplete:
            pytest.exit(
                "Missing or skipped JPEG cases: " + ", ".join(sorted(incomplete)),
                returncode=pytest.ExitCode.TESTS_FAILED,
            )
