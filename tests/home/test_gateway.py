"""The gateway strips /api on the way in, so it must restore it on API redirects coming out.

Found in a local run: /api/timeline?... was redirected by the API to /timeline/?...,
which the gateway served as the web app's HTML, breaking the Timeline page.
"""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def api_redirect_rule() -> tuple[re.Pattern[str], str]:
    template = (ROOT / "orchestration/home/nginx.conf.template").read_text()
    block = template.split("location /api/ {", 1)[1].split("}", 1)[0]
    match = re.search(r'proxy_redirect\s+"?~(\S+?)"?\s+(\S+);', block)
    if not match:
        raise AssertionError("location /api/ has no regex proxy_redirect")
    pattern, replacement = match.groups()
    # nginx uses PCRE with $1 references; this pattern is also valid Python.
    return re.compile(pattern), re.sub(r"\$(\d)", r"\\\1", replacement)


def rewrite(location: str) -> str:
    pattern, replacement = api_redirect_rule()
    return pattern.sub(replacement, location) if pattern.fullmatch(location) else location


def api_block() -> str:
    template = (ROOT / "orchestration/home/nginx.conf.template").read_text()
    return template.split("location /api/ {", 1)[1].split("}", 1)[0]


class GatewayRedirectTests(unittest.TestCase):
    def test_nginx_keeps_the_rewritten_redirect_relative(self):
        # Otherwise nginx rebuilds it as http://<host>:<container port>/..., dropping the
        # browser's real port or HTTPS origin (seen live as http://localhost/api/timeline/).
        self.assertRegex(api_block(), r"absolute_redirect\s+off;")

    def test_api_slash_redirects_keep_the_api_prefix(self):
        self.assertEqual(rewrite("http://localhost:8080/timeline/?start_date=2026-11-28&limit=1"),
                         "/api/timeline/?start_date=2026-11-28&limit=1")
        self.assertEqual(rewrite("http://mac.tail.ts.net/search/?q=beach"), "/api/search/?q=beach")
        self.assertEqual(rewrite("http://mac.tail.ts.net/health/"), "/api/health/")

    def test_redirects_become_relative_so_https_pages_stay_on_https(self):
        self.assertFalse(rewrite("http://mac.tail.ts.net/timeline/").startswith("http:"))

    def test_redirects_to_the_web_app_root_are_untouched(self):
        # The Google Photos callback returns the browser to WEB_APP_URL.
        for location in ("https://mac.tail.ts.net/?google_photos=connected", "https://mac.tail.ts.net/"):
            self.assertEqual(rewrite(location), location)


if __name__ == "__main__":
    unittest.main()
