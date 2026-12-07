"""download_file against local http.server threads (Range, dropped connection, redirects)."""

import hashlib
import logging
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from geocore.acquisition.download import DownloadError, download_file, host_allowed

PAYLOAD = bytes(range(256)) * 800  # 204 800 bytes
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()
MD5 = hashlib.md5(PAYLOAD).hexdigest()
TOKEN = "secret-token-123"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep test output quiet
        return None

    def do_GET(self):  # noqa: N802 (http.server API)
        server = self.server
        server.requests.append({"path": self.path, "range": self.headers.get("Range"),
                                "auth": self.headers.get("Authorization")})
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", server.redirect_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/missing":
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start = 0
        requested = self.headers.get("Range")
        if requested and server.support_range:
            start = int(requested.split("=")[1].split("-")[0])
            body = PAYLOAD[start:]
            self.send_response(206)
            self.send_header("Content-Range",
                             f"bytes {start}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}")
        else:
            body = PAYLOAD
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if server.drops_left > 0:
            server.drops_left -= 1
            self.wfile.write(body[: len(body) // 2])
            self.wfile.flush()
            self.close_connection = True
            return
        self.wfile.write(body)


def _start(support_range=True, drops=0):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests, server.support_range, server.drops_left = [], support_range, drops
    server.redirect_to = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    server.base = f"http://127.0.0.1:{server.server_address[1]}"
    return server


@pytest.fixture()
def servers():
    started = []

    def factory(**kwargs):
        server = _start(**kwargs)
        started.append(server)
        return server

    yield factory
    for server in started:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def session():
    with requests.Session() as client:
        client.trust_env = False  # ignore proxies / netrc of the machine running the tests
        yield client


def test_resume_after_dropped_connection(servers, session, tmp_path):
    server = servers(drops=1)
    dest = tmp_path / "out" / "granule.nc"
    events = []
    result = download_file(f"{server.base}/file.nc", dest, session=session,
                           expected_size=len(PAYLOAD), checksum=SHA256.upper(),
                           checksum_algorithm="SHA-256", chunk_size=8192, backoff_s=0.01,
                           progress=lambda f, s, m: events.append((f, s, m)))
    assert dest.read_bytes() == PAYLOAD
    assert not dest.with_suffix(".nc.part").exists()
    assert result == {"path": str(dest), "bytes": len(PAYLOAD), "checksum_verified": True,
                      "resumed": True, "attempts": 2}
    first, second = server.requests
    assert first["range"] is None
    assert second["range"].startswith("bytes=") and second["range"] != "bytes=0-"
    assert events[-1][:2] == (1.0, "download")
    assert re.fullmatch(r"\d+ / \d+ Mo", events[-1][2])
    assert all(step == "download" for _, step, _ in events)

    # Already complete + verified → no network call at all.
    again = download_file(f"{server.base}/file.nc", dest, session=session,
                          checksum=MD5, checksum_algorithm="md5")
    assert again["attempts"] == 0 and again["checksum_verified"]
    assert len(server.requests) == 2


def test_server_ignoring_range_restarts_from_zero(servers, session, tmp_path):
    server = servers(support_range=False, drops=1)
    dest = tmp_path / "granule.nc"
    result = download_file(f"{server.base}/file.nc", dest, session=session, chunk_size=8192,
                           backoff_s=0.01, checksum=SHA256, checksum_algorithm="sha256")
    assert dest.read_bytes() == PAYLOAD
    assert result["resumed"] is False and result["attempts"] == 2


def test_partial_transfer_can_resume_in_a_later_job_attempt(servers, session, tmp_path):
    from geocore.acquisition.download import RetryableDownloadError

    server = servers(drops=1)
    url = f"{server.base}/file.nc"
    dest = tmp_path / "granule.nc"
    partial = tmp_path / "granule.nc.job.part"
    options = dict(session=session, expected_size=len(PAYLOAD), chunk_size=8192,
                   partial_path=partial, max_retries=0)
    with pytest.raises(RetryableDownloadError):
        download_file(url, dest, **options)
    offset = partial.stat().st_size
    assert 0 < offset < len(PAYLOAD)
    result = download_file(url, dest, **options)
    assert server.requests[-1]["range"] == f"bytes={offset}-"
    assert result["resumed"] and dest.read_bytes() == PAYLOAD


def test_wrong_checksum_raises_and_leaves_no_file(servers, session, tmp_path):
    server = servers()
    dest = tmp_path / "granule.nc"
    with pytest.raises(DownloadError, match="checksum"):
        download_file(f"{server.base}/file.nc", dest, session=session,
                      checksum="0" * 64, checksum_algorithm="SHA-256", backoff_s=0.01)
    assert not dest.exists() and not dest.with_suffix(".nc.part").exists()
    with pytest.raises(DownloadError, match="size"):
        download_file(f"{server.base}/file.nc", dest, session=session,
                      expected_size=len(PAYLOAD) + 1, backoff_s=0.01)
    assert not dest.exists()


def test_http_error_and_retries_exhausted(servers, session, tmp_path):
    server = servers(drops=5)
    with pytest.raises(DownloadError, match="404"):
        download_file(f"{server.base}/missing", tmp_path / "a.nc", session=session)
    with pytest.raises(DownloadError, match="after 2 attempts"):
        download_file(f"{server.base}/file.nc", tmp_path / "b.nc", session=session,
                      max_retries=1, backoff_s=0.01, chunk_size=8192)
    with pytest.raises(DownloadError, match="Unsupported"):
        download_file(f"{server.base}/file.nc", tmp_path / "c.nc", session=session,
                      checksum="00", checksum_algorithm="CRC-77")


def test_bearer_sent_to_allowed_host_not_after_cross_host_redirect(
    servers, session, tmp_path, caplog,
):
    allowed, other = servers(), servers()
    allowed.redirect_to = f"{other.base}/file.nc"
    auth_hosts = (f"127.0.0.1:{allowed.server_address[1]}",)
    caplog.set_level(logging.DEBUG)
    dest = tmp_path / "granule.nc"
    download_file(f"{allowed.base}/redirect", dest, session=session, bearer_token=TOKEN,
                  auth_hosts=auth_hosts, checksum=SHA256, checksum_algorithm="SHA-256")
    assert dest.read_bytes() == PAYLOAD
    assert allowed.requests[0]["auth"] == f"Bearer {TOKEN}"
    assert other.requests[0]["auth"] is None
    assert TOKEN not in caplog.text


def test_bearer_kept_across_same_host_redirect_and_never_sent_by_default(
    servers, session, tmp_path,
):
    server = servers()
    server.redirect_to = f"{server.base}/file.nc"
    download_file(f"{server.base}/redirect", tmp_path / "a.nc", session=session,
                  bearer_token=TOKEN, auth_hosts=("127.0.0.1",))
    assert [entry["auth"] for entry in server.requests] == [f"Bearer {TOKEN}"] * 2
    download_file(f"{server.base}/redirect", tmp_path / "b.nc", session=session,
                  bearer_token=TOKEN)  # default auth_hosts: Earthdata only
    assert [entry["auth"] for entry in server.requests[2:]] == [None, None]


def test_host_allowed_suffix_rules():
    hosts = (".earthdata.nasa.gov", ".earthdatacloud.nasa.gov")
    assert host_allowed("https://urs.earthdata.nasa.gov/oauth", hosts)
    assert host_allowed("https://data.lpdaac.earthdatacloud.nasa.gov/x.nc", hosts)
    assert host_allowed("https://earthdata.nasa.gov/", hosts)
    assert not host_allowed("https://evilearthdata.nasa.gov/", hosts)
    assert not host_allowed("https://earthdata.nasa.gov.evil.com/", hosts)
    assert not host_allowed("https://lp-prod.s3.us-west-2.amazonaws.com/x.nc", hosts)
    assert host_allowed("http://127.0.0.1:8080/x", ("127.0.0.1:8080",))
    assert not host_allowed("http://127.0.0.1:8081/x", ("127.0.0.1:8080",))
