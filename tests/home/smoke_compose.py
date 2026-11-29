"""Exercise the real home stack on an isolated Linux Docker runner."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
import io
import json
import os
import secrets
import select
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from uuid import UUID, uuid4
import wave

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt


ROOT = Path(__file__).resolve().parents[2]
PUBLIC_ORIGIN = "https://memory.smoke.example.test"
ISSUER = "https://identity.smoke.example.test/"
AUDIENCE = "omnimemory-smoke"
MODEL_CONFIG = {
    "embedding_provider": "none",
    "vlm_provider": "none",
    "video_understanding_provider": "none",
    "audio_understanding_provider": "none",
    "ocr_provider": "none",
    "chat_provider": "none",
    "maps_geocoding_provider": "none",
    "dashboard_cache_ttl_seconds": 0,
}


def log(message: str) -> None:
    print(message, flush=True)


def wait_until(check, description: str, timeout: int = 90):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        result = check()
        if result:
            return result
        sleep(1)
    raise AssertionError(f"Timed out waiting for {description}")


class Project:
    def __init__(self, name: str, port: int, directory: Path, common: dict[str, str]):
        media = directory / name
        media.mkdir()
        # The disposable RustFS container uses a different UID from the runner.
        media.chmod(0o777)
        env_file = directory / f"{name}.env"
        settings = dict(common, OMNI_MEDIA_DIRECTORY=str(media),
                        OMNI_MEDIA_ID=str(uuid4()), OMNI_HTTP_PORT=str(port))
        env_file.touch(mode=0o600)
        env_file.write_text("".join(f"{key}={value}\n" for key, value in settings.items()))
        self.prefix = [
            "docker", "compose", "--project-name", name, "--env-file", str(env_file),
            "-f", str(ROOT / "compose.home.yml"), "-f", str(directory / "smoke.compose.yml"),
        ]
        self.address = f"http://127.0.0.1:{port}"
        subprocess.run(["python3", "scripts/home_preflight.py", "--env-file",
                        str(env_file), "--initialize-media"], cwd=ROOT, check=True)

    def run(self, *args: str, capture: bool = False, check: bool = True) -> str:
        return subprocess.run(
            [*self.prefix, *args], cwd=ROOT, check=check, text=True,
            stdout=subprocess.PIPE if capture else None, timeout=400,
        ).stdout or ""

    def psql(self, *args: str) -> list[str]:
        return [*self.prefix, "exec", "-T", "postgres", "psql", "-qAt",
                "-v", "ON_ERROR_STOP=1", "-U", "omnimemory", *args]

    def sql(self, statement: str) -> str:
        return subprocess.check_output(self.psql("-c", statement), text=True, timeout=20).strip()

    def request(self, method: str, path: str, token: str | None = None,
                *, data: dict | bytes | None = None, headers=None, expected: int = 200):
        request_headers = dict(headers or {})
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        if isinstance(data, dict):
            request_headers["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        request = Request(self.address + path, data=data, headers=request_headers, method=method)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            body = response.read()
            if response.status != expected:
                # Signed URLs and bearer tokens must never enter runner logs.
                route = urlsplit(path).path
                code = ""
                if route.startswith("/objects/"):
                    try:
                        value = ElementTree.fromstring(body).findtext("Code") or ""
                        if value.isascii() and value.isalnum():
                            code = f" ({value})"
                    except ElementTree.ParseError:
                        pass
                raise AssertionError(f"{method} {route}: expected HTTP {expected}, got {response.status}{code}")
            return body

    def api(self, method: str, path: str, token: str | None = None, **kwargs):
        return json.loads(self.request(method, "/api" + path, token, **kwargs))

    def signed_path(self, url: str) -> str:
        signed = urlsplit(url)
        assert f"{signed.scheme}://{signed.netloc}" == PUBLIC_ORIGIN, "Signed URL has an unexpected public origin"
        assert signed.path.startswith("/objects/originals/") and signed.query, "Missing signed bucket path"
        # The remote test runner reaches the same gateway over loopback HTTP.
        return urlunsplit(("", "", signed.path, signed.query, ""))

    def ready(self) -> None:
        def healthy() -> bool:
            try:
                return self.api("GET", "/health/db") == {"status": "ok"} and (
                    self.api("GET", "/health/celery") == {"status": "pong"}
                )
            # OSError covers URLError and connections a restarting gateway drops.
            except (AssertionError, OSError):
                return False

        wait_until(healthy, "database and worker behind the production gateway")
        self.request("GET", "/gateway-health", expected=204)
        assert b"<html" in self.request("GET", "/").lower(), "Production web document is missing"
        self.api("GET", "/households/me", expected=401)
        count = self.sql("SELECT count(*) FROM schema_migrations")
        assert int(count) > 0, "The production migration job did not run"
        log(f"Gateway, API, database and Celery are healthy; {count} migrations applied")

    def backup(self, source_count: int) -> str:
        self.run("stop", "gateway", "beat", "worker", "api")
        try:
            result = self.run("--profile", "ops", "run", "--rm", "backup", "create",
                              "--offline", "--media-dir", "/media-check", "--allow-same-disk",
                              capture=True)
            path = json.loads(result)["backup"]
            verified = self.run("--profile", "ops", "run", "--rm", "backup", "verify", path,
                                capture=True)
            assert json.loads(verified)["counts"]["source_items"] == source_count
            log(f"Verified offline archive with {source_count} source items")
            return path
        finally:
            self.run("start", "api", "gateway", "worker", "beat")


def token_for(key, subject: str) -> str:
    return jwt.encode(
        {"iss": ISSUER, "sub": subject, "aud": AUDIENCE, "exp": int(time()) + 1800,
         "email": f"{subject}@example.test", "email_verified": True, "name": subject.title()},
        key, algorithm="RS256", headers={"kid": "smoke"},
    )


def wav_fixture(amplitude: int) -> bytes:
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        wav.writeframes(amplitude.to_bytes(2, "little", signed=True) * 8000)
    return data.getvalue()


def ingest(project: Project, owner: str, filename: str, payload: bytes, external_id: str):
    upload = project.api("POST", "/storage/upload-sessions", owner, data={
        "idempotency_key": external_id, "filename": filename,
        "content_type": "audio/wav", "size_bytes": len(payload),
    })
    session_path = f"/storage/upload-sessions/{upload['session_id']}"
    signed = project.api("POST", f"{session_path}/parts", owner, data={"part_numbers": [1]})
    project.request("PUT", project.signed_path(signed["urls"]["1"]), data=payload)
    upload = project.api("POST", f"{session_path}/complete", owner, data={"parts": []})
    options = {
        "storage_key": upload["storage_key"], "item_type": "audio", "content_type": "audio/wav",
        "original_filename": filename, "size_bytes": len(payload), "duration_sec": 1,
        "captured_at": datetime.now(UTC).isoformat(), "external_id": external_id,
    }
    result = project.api("POST", "/upload/ingest", owner, data=options)
    return result, options


def job(project: Project, owner: str, item_id: str):
    result = project.api("GET", f"/memory/jobs?source_item_id={item_id}", owner)["jobs"]
    assert len(result) == 1, f"Expected one durable job, saw {len(result)}"
    return result[0]


def await_job(project: Project, owner: str, item_id: str, status: str):
    def observed():
        current = job(project, owner, item_id)
        if current["status"] == "failed":
            raise AssertionError(f"Processing failed: {current['last_error']}")
        return current if current["status"] == status else None

    return wait_until(observed, f"processing job to reach {status}")


@contextmanager
def hold_source_row(project: Project, item_id: str):
    # Park the worker mid-attempt using a disposable PostgreSQL row lock.
    item_id = str(UUID(item_id))
    with subprocess.Popen(project.psql(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as process:
        try:
            process.stdin.write(f"BEGIN;\nSELECT id FROM source_items WHERE id = '{item_id}' FOR UPDATE;\n")
            process.stdin.flush()
            ready, _, _ = select.select([process.stdout], [], [], 10)
            if not ready or process.stdout.readline().strip() != item_id:
                raise AssertionError("Could not lock the synthetic source row")
            yield
        finally:
            process.stdin.close()
            if process.poll() is None:
                process.wait(timeout=10)


def timeline_items(project: Project, token: str) -> list[str]:
    days = project.api("GET", "/timeline?tz_offset_minutes=0", token)
    return [item["id"] for day in days for item in day["items"]]


def search(project: Project, token: str, query: str) -> set[str]:
    response = project.api("POST", "/memory/search", token, data={
        "query": query, "context_types": ["activity_context"], "tz_offset_minutes": 0,
    })
    # A source can also produce episodes and summary hits. Match its own
    # fixture context rather than assuming that search returns exactly one hit.
    return {entry["context_id"] for entry in response["hits"]
            if entry["episode_id"] is None and entry["summary"] == query}


def download(project: Project, token: str, key: str, expected: int = 200):
    signed = project.api("POST", "/storage/download-url", token, data={"key": key}, expected=expected)
    return project.signed_path(signed["url"]) if expected == 200 else None


def exercise(source: Project, target: Project, owner: str, member: str) -> None:
    source.run("config", "--quiet")
    source.run("build", "migrate", "gateway")
    source.run("up", "-d", "--wait", "--wait-timeout", "180")
    source.ready()

    source.api("POST", "/households", owner, data={"name": "Smoke household"})
    invite = source.api("POST", "/households/invitations", owner)["code"]
    household = source.api("POST", "/households/join", member, data={"code": invite})
    assert len(household["members"]) == 2

    source.run("stop", "worker")
    original = wav_fixture(0)
    uploaded, request = ingest(source, owner, "quartzfield.wav", original, "kept-source")
    item_id = uploaded["item_id"]
    with hold_source_row(source, item_id):
        source.run("start", "worker")
        assert await_job(source, owner, item_id, "running")["attempts"] == 1
        source.run("kill", "-s", "SIGKILL", "worker")
    job_id = str(UUID(uploaded["task_id"]))
    assert source.sql(f"UPDATE processing_jobs SET heartbeat_at = now() - interval '1 hour' "
                      f"WHERE id = '{job_id}' AND status = 'running' RETURNING id") == job_id
    source.run("up", "-d", "--no-deps", "worker")
    finished = await_job(source, owner, item_id, "succeeded")
    assert finished["attempts"] == 2 and finished["completed_steps"]
    repeated = source.api("POST", "/upload/ingest", owner, data=request)
    assert repeated["status"] == "duplicate" and repeated["item_id"] == item_id
    assert timeline_items(source, owner).count(item_id) == 1
    assert len(source.api("GET", f"/memory/jobs?source_item_id={item_id}", owner)["jobs"]) == 1
    log("Running worker was killed; beat recovered the lease and exactly one timeline item completed")

    kept_key = request["storage_key"]
    cached_link = download(source, owner, kept_key)
    assert source.request("GET", cached_link, headers={"Range": "bytes=0-31"}, expected=206) == original[:32]
    source.request("GET", urlsplit(cached_link).path, expected=403)
    assert any(item["id"] == item_id for item in source.api("GET", "/dashboard/stats", owner)["recent_items"])

    context_ids = search(source, owner, "quartzfield")
    assert len(context_ids) == 1, "Expected the worker's synthetic audio context in text search"
    assert item_id not in timeline_items(source, member)
    source.api("GET", f"/timeline/items/{item_id}", member, expected=404)
    assert not search(source, member, "quartzfield")
    download(source, member, kept_key, expected=404)
    grant = source.api("POST", "/memory/grants", owner, data={
        "resource_type": "source_item", "resource_id": item_id,
    })["grant_id"]
    assert item_id in timeline_items(source, member)
    assert source.api("GET", f"/timeline/items/{item_id}", member)["id"] == item_id
    assert search(source, member, "quartzfield") == context_ids
    for context_id in context_ids:
        source.api("GET", f"/memory/context/{context_id}", member)
    assert source.request("GET", download(source, member, kept_key)) == original
    source.api("DELETE", f"/memory/grants/{grant}", owner)
    assert item_id not in timeline_items(source, member)
    source.api("GET", f"/timeline/items/{item_id}", member, expected=404)
    assert not search(source, member, "quartzfield")
    download(source, member, kept_key, expected=404)
    log("Two identities verified private access, sharing, revocation, and signed Range playback")

    deleted, forgotten_request = ingest(source, owner, "forgetmeadow.wav", wav_fixture(100), "forgotten-source")
    forgotten_id = deleted["item_id"]
    await_job(source, owner, forgotten_id, "succeeded")
    forgotten_contexts = search(source, owner, "forgetmeadow")
    assert forgotten_contexts, "The old backup must contain a searchable fixture to forget"
    old = source.backup(source_count=2)
    wait_until(lambda: _gateway_responds(source, owner), "source gateway after backup")
    source.api("DELETE", f"/timeline/items/{forgotten_id}", owner)
    new = source.backup(source_count=1)

    target.run("up", "-d", "postgres", "rustfs", "qdrant")
    target.run("run", "--rm", "storage-init")
    result = target.run("--profile", "ops", "run", "--rm", "backup", "restore", old,
                        "--reconcile-with", str(PurePosixPath(new) / "tombstones.jsonl"), capture=True)
    report = json.loads(result)
    assert report["counts"]["source_items"] == 1 and report["reconciled_deletions"] >= 1
    target.run("run", "--rm", "--no-deps", "--entrypoint", "/app/.venv/bin/python",
               "api", "-m", "app.scripts.reindex_context_embeddings")
    target.run("up", "-d", "--wait", "--wait-timeout", "180")
    target.ready()
    assert timeline_items(target, owner) == [item_id]
    assert target.request("GET", download(target, owner, kept_key)) == original
    assert search(target, owner, "quartzfield") == context_ids
    assert not search(target, owner, "forgetmeadow")
    assert item_id not in timeline_items(target, member)
    download(target, member, kept_key, expected=404)
    download(target, owner, forgotten_request["storage_key"], expected=404)
    forgotten = target.api("GET", "/memory/forgotten-imports", owner)["imports"]
    assert any(entry["external_id"] == "forgotten-source" for entry in forgotten)
    log("Verified the restored original, search, privacy, and forgotten import block in a fresh stack")


def _gateway_responds(project: Project, owner: str) -> bool:
    try:
        project.api("GET", "/households/me", owner)
    # OSError covers URLError and connections a restarting gateway drops.
    except (AssertionError, OSError):
        return False
    return True


def main() -> None:
    with TemporaryDirectory(prefix="omni-compose-smoke-") as work:
        directory = Path(work)
        # Containers must traverse the test directory to read bind mounts.
        directory.chmod(0o755)
        backups = directory / "backups"
        backups.mkdir()
        jwks = directory / "jwks.json"
        # JSON is valid YAML; use the same mounted config path as a home install.
        config = directory / "omnimemory.yaml"
        config.write_text(json.dumps(MODEL_CONFIG))
        (directory / "smoke.compose.yml").write_text(
            "services:\n"
            "  api:\n"
            "    environment:\n"
            "      OIDC_JWKS_URL: http://gateway/smoke-jwks.json\n"
            "  gateway:\n"
            "    volumes:\n"
            f"      - {jwks}:/usr/share/nginx/html/smoke-jwks.json:ro\n"
        )
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pubkey = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
        jwks.write_text(json.dumps({"keys": [dict(pubkey, kid="smoke", alg="RS256", use="sig")]}))
        common = {
            "OMNI_PUBLIC_BASE_URL": PUBLIC_ORIGIN,
            "OIDC_ISSUER_URL": ISSUER,
            "OIDC_JWKS_URL": f"{ISSUER}jwks",
            "OIDC_AUDIENCE": AUDIENCE,
            "OIDC_CLIENT_ID": AUDIENCE,
            "OIDC_AUTH_URL": f"{ISSUER}authorize",
            "OIDC_TOKEN_URL": f"{ISSUER}token",
            "OMNI_CONFIG_FILE": str(config),
            "S3_ACCESS_KEY_ID": secrets.token_hex(12),
            "OMNI_BACKUP_DIRECTORY": str(backups),
            "OMNI_MIN_FREE_BYTES": "1073741824",
            **{name: secrets.token_hex(20) for name in (
                "POSTGRES_PASSWORD", "REDIS_PASSWORD", "S3_SECRET_ACCESS_KEY", "DEVICE_TOKEN_SECRET",
            )},
        }
        project_suffix = uuid4().hex[:8]
        source = Project(f"omni-smoke-source-{project_suffix}", 18080, directory, common)
        target = Project(f"omni-smoke-restore-{project_suffix}", 18081, directory, common)
        owner, member = token_for(key, "owner"), token_for(key, "member")
        if os.getenv("GITHUB_ACTIONS") == "true":
            for secret in (owner, member, common["POSTGRES_PASSWORD"], common["REDIS_PASSWORD"],
                           common["S3_SECRET_ACCESS_KEY"], common["DEVICE_TOKEN_SECRET"]):
                log(f"::add-mask::{secret}")
        try:
            exercise(source, target, owner, member)
        except Exception:
            for project in (source, target):
                project.run("ps", "-a", check=False)
                project.run("logs", "--tail", "35", "gateway", "api", "worker",
                            "beat", "migrate", "storage-init", "rustfs", check=False)
            raise
        finally:
            for project in (source, target):
                project.run("down", "--volumes", "--remove-orphans", check=False)
            # The containers can create owner-only files under this disposable directory.
            subprocess.run(["docker", "run", "--rm", "-v", f"{directory}:/smoke",
                            "postgres:15-alpine", "sh", "-c",
                            'rm -rf /smoke/backups /smoke/"$1" /smoke/"$2"', "sh",
                            f"omni-smoke-source-{project_suffix}", f"omni-smoke-restore-{project_suffix}"],
                           check=True)


if __name__ == "__main__":
    main()
