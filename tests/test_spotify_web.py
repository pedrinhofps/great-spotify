"""OAuth e API simulados, com loopback real. Dados sensíveis só são criados em memória."""

from datetime import datetime, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import secrets
import socket
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from gi.repository import Gio, GLib

from great_spotify.spotify_api import SpotifyApi, make_url, next_query
from great_spotify.spotify_credentials import ConnectionFile, Tokens
from great_spotify.spotify_http import API, ACCOUNTS, HttpResult, MAX_RESPONSE, SpotifyHttp, retry_after
from great_spotify.spotify_pkce import Authorization, challenge
from great_spotify.spotify_session import SpotifySession
from gi.repository import Soup


def spin(predicate, timeout=3):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        while ctx.pending():
            ctx.iteration(False)
        if predicate():
            return
        time.sleep(.002)
    raise AssertionError("A operação assíncrona não terminou.")


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def oauth_response(scopes="", expires=3600):
    return dict(access_token=secrets.token_urlsafe(), refresh_token=secrets.token_urlsafe(),
                token_type="Bearer", expires_in=expires, scope=scopes)


class PkceTests(unittest.TestCase):
    def setUp(self):
        self.port = local_port()
        self.url = []
        self.results = []
        self.browser = Soup.Session(timeout=2)
        self.attempt = Authorization(secrets.token_hex(16), frozenset(), lambda *r: self.results.append(r),
                                     port=self.port, browser=lambda url, *_args: self.url.append(url))
        self.addCleanup(self.attempt.cancel)
        self.attempt.start()

    def visit(self, fields, *, path="/callback", method="GET", host=None):
        address = f"http://127.0.0.1:{self.port}{path}?" + urlencode(fields)
        msg = Soup.Message.new(method, address)
        if host:
            msg.get_request_headers().replace("Host", host)
        received = []

        def response(session, result):
            try:
                received.append(session.send_and_read_finish(result).get_data())
            except GLib.Error:
                received.append(b"")

        self.browser.send_and_read_async(msg, 0, None, response)
        spin(lambda: received)
        return msg.get_status(), received[0]

    def test_verifier_state_validated_and_listener_closed_after_callback(self):
        params = parse_qs(urlsplit(self.url[0]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertNotIn("scope", params)
        self.assertNotIn("code_verifier", params)
        self.assertEqual(params["code_challenge"], [challenge(self.attempt.verifier)])
        self.assertTrue(43 <= len(self.attempt.verifier) <= 128)
        code = secrets.token_urlsafe() + "+/=&"
        state = params["state"][0]
        for fields, path, method in [
            ({"state": secrets.token_urlsafe(), "code": code}, "/callback", "GET"),
            ({"state": state, "code": code}, "/wrong", "GET"),
            ({"state": state, "code": code}, "/callback", "POST"),
            ({"state": state, "error": "access_denied", "code": code}, "/callback", "GET"),
            ([("state", state), ("state", state), ("code", code)], "/callback", "GET"),
        ]:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.visit(fields, path=path, method=method)[0], 400)
                self.assertFalse(self.results)
        self.assertEqual(self.visit({"state": state, "code": code}, host="example.invalid")[0], 400)
        status, data = self.visit({"state": state, "code": code})
        self.assertEqual(status, 200)
        self.assertNotIn(code.encode(), data)
        self.assertNotIn(state.encode(), data)
        spin(lambda: len(self.results) == 1)
        self.assertEqual(self.results[0][:2], ("", code))
        self.assertEqual(params["code_challenge"], [challenge(self.results[0][2])])
        self.assertIsNone(self.attempt.server)
        self.assertEqual(self.visit({"state": state, "code": code})[0], 0)
        self.assertEqual(len(self.results), 1)

    def test_consent_denied(self):
        state = self.attempt.state
        status, _ = self.visit({"state": state, "error": "access_denied", "error_description": "Consent denied"})
        self.assertEqual(status, 200)
        spin(lambda: self.results)
        self.assertEqual(self.results[0][:3], ("denied", None, None))

    def test_valid_callback_with_extension_reaches_the_token_exchange(self):
        code = secrets.token_urlsafe()
        status, _ = self.visit({"state": self.attempt.state, "code": code, "extension": "optional"})
        self.assertEqual(status, 200)
        spin(lambda: self.results)
        self.assertEqual(self.results[0][:2], ("", code))
        self.assertIsNone(self.attempt.server)

    def test_browser_retry_while_the_first_response_finishes_never_consumes_twice(self):
        fields = {"state": self.attempt.state, "code": secrets.token_urlsafe()}
        complete = self.attempt._finish_accepted
        with patch.object(self.attempt, "_finish_accepted", return_value=GLib.SOURCE_REMOVE):
            self.assertEqual(self.visit(fields)[0], 200)
            self.assertEqual(self.visit(fields)[0], 409)
            self.assertFalse(self.results)
        complete()
        complete()
        self.assertEqual([result[:2] for result in self.results], [("", fields["code"])])
        self.assertIsNone(self.attempt.server)

    def test_cancel_expire_and_busy_port(self):
        with socket.socket() as check:
            with self.assertRaises(OSError):
                check.bind(("127.0.0.1", self.port))
        other = Authorization(secrets.token_hex(16), frozenset(), lambda *r: self.results.append(r),
                              port=self.port, browser=lambda *_: self.fail("Abriu navegador com porta ocupada."))
        other.start()
        self.assertEqual(self.results[0][0], "port_busy")
        self.attempt.cancel()
        self.assertEqual(self.results[1][0], "cancelled")

        expired = Authorization(secrets.token_hex(16), frozenset(), lambda *r: self.results.append(r),
                                port=local_port(), timeout=0, browser=lambda *_: None)
        expired.start()
        spin(lambda: len(self.results) == 3)
        self.assertEqual(self.results[2][0], "expired")
        self.assertIsNone(expired.server)


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.port = local_port()
        self.server = Soup.Server()
        self.server.listen(Gio.InetSocketAddress.new_from_string("127.0.0.1", self.port), 0)
        self.addCleanup(self.server.disconnect)
        self.server.add_handler(None, self.serve)
        self.status = 200
        self.data = b'{"ok": true}'
        self.headers = {}
        self.content_type = "application/json"
        self.calls = []
        self.hang = False
        self.http = SpotifyHttp(timeout=1, message_factory=lambda method, url: Soup.Message.new(
            method, f"http://127.0.0.1:{self.port}" + urlsplit(url).path))

    def serve(self, _server, message, path, _query):
        self.calls.append(path)
        if self.hang:
            message.pause()
            return
        for name, value in self.headers.items():
            message.get_response_headers().replace(name, value)
        message.set_status(self.status, None)
        message.set_response(self.content_type, Soup.MemoryUse.COPY, self.data)

    def fetch(self, *, auth=False, cancel=None):
        results = []
        self.http.request("POST" if auth else "GET", ACCOUNTS + "/api/token" if auth else API + "/v1/me",
                          results.append, cancel=cancel or Gio.Cancellable(), form=auth)
        if cancel is not None:
            spin(lambda: self.calls)
            cancel.cancel()
        spin(lambda: results)
        return results[0]

    def test_status_and_redaction(self):
        self.data = json.dumps({"error": secrets.token_urlsafe()}).encode()
        for status, expected in ((400, "invalid_request"), (401, "unauthorized"), (403, "forbidden"),
                                 (404, "not_found"), (429, "rate_limited"), (503, "unavailable")):
            with self.subTest(status=status):
                self.status, self.headers = status, {"Retry-After": "15"}
                response = self.fetch()
                self.assertEqual(response.error, expected)
                self.assertIsNone(response.data)
                self.assertEqual(response.retry_after, 15 if status == 429 else None)
        self.status = 400
        self.data = b'{"error":"invalid_grant"}'
        self.assertEqual(self.fetch(auth=True).error, "invalid_grant")

    def test_quota_error_is_distinct_and_keeps_retry_after(self):
        self.status = 429
        self.headers = {"Retry-After": "120"}
        self.data = b'{"error":{"reason":"QUOTA_EXCEEDED"}}'
        response = self.fetch()
        self.assertEqual(response.error, "quota_exceeded")
        self.assertEqual(response.retry_after, 120)
        self.assertIsNone(response.data)

    def test_json_limit_and_redirect(self):
        self.headers = {"Cache-Control": "private, max-age=20, no-store"}
        response = self.fetch()
        self.assertEqual(response.data, {"ok": True})
        self.assertEqual(response.cache_seconds, 0)
        for bad in (b"{{", b"[]x", b"42", b'{"a": NaN}', b"\xff"):
            self.data = bad
            self.assertEqual(self.fetch().error, "invalid_response")
        self.data = b" " * (MAX_RESPONSE + 1)
        self.assertEqual(self.fetch().error, "response_limit")
        self.status, self.data = 302, b""
        self.headers = {"Location": f"http://127.0.0.1:{self.port}/escape"}
        self.assertEqual(self.fetch().error, "invalid_response")
        self.assertNotIn("/escape", self.calls)

    def test_timeout_and_cancellation(self):
        self.hang = True
        self.assertEqual(self.fetch().error, "timeout")
        self.calls.clear()
        self.assertEqual(self.fetch(cancel=Gio.Cancellable()).error, "cancelled")

    def test_retry_after_formats(self):
        self.assertEqual(retry_after("93"), 93)
        date = format_datetime(datetime.fromtimestamp(1000, timezone.utc), usegmt=True)
        self.assertEqual(retry_after(date, lambda: 975), 25)
        self.assertIsNone(retry_after("invalid"))


class FakeHttp:
    def __init__(self):
        self.requests = []

    def request(self, method, url, done, **options):
        self.requests.append((method, url, done, options))

    def respond(self, result, index=-1):
        self.requests[index][2](result)


class ImmediateConnectionFile(ConnectionFile):
    fail_save = False

    def save(self, config):
        if self.fail_save:
            raise OSError("Falha de gravação simulada.")
        super().save(config)

    @staticmethod
    def dispatch(operation, callback):
        try:
            value = operation()
        except OSError:
            callback(False, None)
        else:
            callback(True, value)


class FakeVault:
    def __init__(self, available=True):
        self.available = available
        self.value = None
        self.fail_clear = False
        self.fail_store = False

    def detect(self, done):
        done(self.available)

    def perform(self, method, value, done):
        if not self.available:
            done(False, None)
        elif method == "lookup":
            done(True, self.value)
        elif method == "store":
            if not self.fail_store:
                self.value = value
            done(not self.fail_store, not self.fail_store)
        elif method == "clear":
            if not self.fail_clear:
                self.value = None
            done(not self.fail_clear, not self.fail_clear)


class FakeAuthorization:
    def __init__(self, identifier, scopes, done):
        self.done = done
        self.scopes = scopes

    def start(self):
        pass

    def complete(self):
        self.done("", secrets.token_urlsafe(), secrets.token_urlsafe(64), "http://127.0.0.1:8765/callback")

    def cancel(self):
        self.done("cancelled", None, None, None)


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name, "spotify-connection.json")
        self.file = ImmediateConnectionFile(self.path)
        self.http, self.vault = FakeHttp(), FakeVault()
        self.now = 10_000
        self.identifier = secrets.token_hex(16)
        self.session = self.new_session()
        self.api = SpotifyApi(self.session, self.http)
        self.addCleanup(self.session.close)
        self.addCleanup(self.api.close)

    def new_session(self):
        session = SpotifySession(self.http, self.file, self.vault, FakeAuthorization, clock=lambda: self.now)
        session.initialize()
        return session

    def login(self, scopes=("user-library-read",), expires=3600):
        self.session.connect(self.identifier, frozenset(scopes))
        self.session.pending.complete()
        value = oauth_response(" ".join(scopes), expires=expires)
        self.http.respond(HttpResult(data=value))
        self.assertTrue(self.session.status()["connected"])
        return value

    def test_persist_restore_disconnect_redaction_and_rotation(self):
        with self.assertNoLogs(level="DEBUG"):
            initial = self.login(expires=2)
            self.assertEqual(self.session.status()["storage"], "secure")
            old = self.new_session()
            self.assertEqual(old.status()["scopes"], ["user-library-read"])
            old.close()
            self.now += 3
            self.assertEqual(self.session.status()["state"], "needs_refresh")
            granted = []
            for _ in range(3):
                self.session.access(frozenset(), lambda token, err: granted.append((bool(token), err)))
            self.assertEqual(len(self.http.requests), 2)
            rotated = oauth_response("user-library-read")
            self.http.respond(HttpResult(data=rotated))
            self.assertEqual(granted, [(True, "")] * 3)
            self.assertTrue(self.session.tokens.refresh == rotated["refresh_token"])
            public = self.path.read_text() + json.dumps(self.session.status())
            for value in (initial, rotated):
                for name in ("access_token", "refresh_token"):
                    self.assertFalse(value[name] in public)
            self.session.disconnect()
            self.assertIsNone(self.vault.value)
            self.assertFalse(self.new_session().status()["connected"])

    def test_late_wallet_retries_restore_without_login(self):
        self.login()
        self.vault.available = False
        restored = self.new_session()
        self.addCleanup(restored.close)
        self.assertEqual(restored.state, "vault_failed")
        self.assertTrue(self.file.load().restore)
        self.vault.available = True
        spin(lambda: restored.status()["connected"], timeout=5)
        self.assertTrue(restored.saved)
        self.assertEqual(restored.tokens.scopes, self.session.tokens.scopes)
        self.assertEqual(len(self.http.requests), 1)

    def test_interrupted_refresh_keeps_previous_restorable_entry(self):
        self.login(expires=1)
        self.now += 2
        writes = []
        original = self.vault.perform
        def delayed(operation, value, callback):
            if operation == "store":
                writes.append(value)
            else:
                original(operation, value, callback)
        self.vault.perform = delayed
        self.session.access(frozenset(), lambda *_: None)
        self.http.respond(HttpResult(data=oauth_response("user-library-read")))
        self.assertEqual(len(writes), 1)
        self.assertTrue(self.file.load().restore)
        restored = self.new_session()
        self.assertTrue(restored.saved)
        restored.close()

    def test_rotation_retries_wallet_write_without_second_http_request(self):
        self.login(expires=1)
        self.now += 2
        self.vault.fail_store = True
        self.session.access(frozenset(), lambda *_: None)
        self.http.respond(HttpResult(data=oauth_response("user-library-read")))
        self.assertFalse(self.session.saved)
        self.assertTrue(self.file.load().restore)
        self.vault.fail_store = False
        spin(lambda: self.session.saved, timeout=5)
        restored = self.new_session()
        self.assertEqual(restored.tokens, self.session.tokens)
        self.assertEqual(len(self.http.requests), 2)
        restored.close()

    def test_memory_only_and_client_change(self):
        self.vault.available = False
        self.login(scopes=())
        self.assertEqual(self.session.status()["storage"], "memory")
        self.assertFalse(self.new_session().status()["connected"])
        new_id = secrets.token_hex(16)
        self.session.set_client_id(new_id)
        self.assertEqual(self.new_session().status()["clientId"], new_id)
        self.assertIsNone(self.session.tokens)

    def test_failed_clear_never_restores_and_can_retry(self):
        self.login()
        self.vault.fail_clear = True
        self.session.disconnect()
        self.assertTrue(self.session.status()["cleanup"])
        self.assertFalse(self.new_session().status()["connected"])
        self.vault.fail_clear = False
        self.session.disconnect()
        self.assertIsNone(self.vault.value)
        self.assertFalse(self.session.status()["cleanup"])

    def test_full_scope_upgrade_checks_same_account_before_touching_vault(self):
        from great_spotify.spotify_credentials import SCOPES

        self.login()
        original = self.vault.value
        cases = (("outra-conta", False, "account_mismatch"),
                 ("conta-original", True, "upgrade_store_failed"),
                 ("conta-original", False, "connected"))
        for account, fail_store, expected in cases:
            self.vault.fail_store = fail_store
            self.session.connect(self.identifier, SCOPES, account="conta-original")
            self.assertEqual(self.session.pending.scopes, SCOPES)
            self.session.pending.complete()
            self.http.respond(HttpResult(data=oauth_response(" ".join(SCOPES))))
            self.assertEqual(self.vault.value, original)
            self.assertTrue(self.http.requests[-1][1].endswith("/v1/me"))
            self.http.respond(HttpResult(data={"type": "user", "account_id": account}))
            self.assertEqual(self.session.state, expected)
            if expected != "connected":
                self.assertEqual(self.vault.value, original)
                self.assertEqual(self.session.tokens.scopes, frozenset({"user-library-read"}))
        self.assertEqual(self.new_session().tokens.scopes, SCOPES)

    def test_failed_marker_does_not_restore_superseded_account(self):
        self.login()
        self.session.connect(self.identifier, frozenset({"user-library-modify"}))
        self.session.pending.complete()
        self.file.fail_save = True
        self.http.respond(HttpResult(data=oauth_response("user-library-read user-library-modify")))
        self.assertEqual(self.session.status()["storage"], "memory")
        self.assertIsNone(self.vault.value)
        self.assertFalse(self.new_session().status()["connected"])

    def test_simultaneous_refresh_failure_and_revocation(self):
        self.login(expires=2)
        results = []
        for _ in range(3):
            self.session.access(frozenset(), lambda token, err: results.append(err))
        self.http.respond(HttpResult(error="rate_limited", retry_after=10))
        self.session.access(frozenset(), lambda token, err: results.append(err))
        self.assertEqual(results, ["rate_limited"] * 4)
        self.assertEqual(len(self.http.requests), 2)
        self.session.retry_at = 0
        self.session.access(frozenset(), lambda token, err: results.append(err))
        self.http.respond(HttpResult(error="invalid_grant"))
        self.assertEqual(results[-1], "unauthorized")
        self.assertIsNone(self.vault.value)
        self.assertEqual(self.session.status()["state"], "unauthorized")

    def test_cancel_exchange_drops_late_result_even_during_new_exchange(self):
        self.session.connect(self.identifier)
        self.session.pending.complete()
        self.session.cancel()
        self.assertTrue(self.http.requests[0][3]["cancel"].is_cancelled())
        self.session.connect(self.identifier)
        self.session.pending.complete()
        self.http.respond(HttpResult(data=oauth_response()), index=0)
        self.assertFalse(self.session.status()["connected"])
        self.http.respond(HttpResult(data=oauth_response()))
        self.assertTrue(self.session.status()["connected"])
        self.assertEqual(self.session.status()["scopes"], [])

    def test_incremental_permissions_only_require_the_granted_subset(self):
        self.login()
        result = []
        self.session.connect(self.identifier, frozenset({"user-library-modify"}))
        self.assertEqual(self.session.pending.scopes, {"user-library-read", "user-library-modify"})
        self.session.pending.complete()
        self.http.respond(HttpResult(data=oauth_response("user-library-read")))
        self.session.access(frozenset({"user-library-read"}), lambda tok, err: result.append(err))
        self.session.access(frozenset({"user-library-modify"}), lambda tok, err: result.append(err))
        self.assertEqual(result, ["", "insufficient_scope"])

    def test_api_dedup_cache_cancel_and_stale(self):
        self.login()
        results = []
        path = "/me/library/contains"
        cancel = self.api.request("GET", path, results.append, cache_seconds=4)
        self.api.request("GET", path, results.append, cache_seconds=4)
        self.assertEqual(len(self.http.requests), 2)
        cancel()
        spin(lambda: results)
        self.assertEqual(results[0].error, "cancelled")
        self.http.respond(HttpResult(data=[False]))
        self.assertEqual(results[1].data, [False])
        self.api.request("GET", path, results.append, cache_seconds=4)
        self.assertEqual(results[2].data, [False])
        self.assertEqual(len(self.http.requests), 2)
        self.api.request("GET", path, results.append, cache_seconds=4, query={"limit": 1})
        self.http.respond(HttpResult(data=[True], cache_seconds=0))
        self.api.request("GET", path, results.append, cache_seconds=4, query={"limit": 1})
        self.assertEqual(len(self.http.requests), 4)
        self.session.disconnect()
        self.assertEqual(results[4].error, "stale")
        self.http.respond(HttpResult(data=[True]))
        self.assertEqual(len(results), 5)

    def test_api_401_then_renew_and_no_automatic_write_retry(self):
        self.login()
        results = []
        self.api.request("GET", "/me/tracks", results.append)
        self.http.respond(HttpResult(error="unauthorized"))
        self.assertEqual(self.http.requests[-1][1], ACCOUNTS + "/api/token")
        value = oauth_response("user-library-read")
        del value["refresh_token"]
        old_refresh = self.session.tokens.refresh
        self.http.respond(HttpResult(data=value))
        self.assertTrue(self.session.tokens.refresh == old_refresh)
        self.http.respond(HttpResult(data={"items": []}))
        self.assertEqual(results[0].data, {"items": []})
        for error in ("forbidden", "unavailable", "unauthorized"):
            before = len(self.http.requests)
            self.api.request("PUT", "/me/library", results.append)
            self.http.respond(HttpResult(error=error))
            self.assertEqual(results[-1].error, error)
            self.assertEqual(len(self.http.requests), before + 1)
        self.api.request("GET", "/me/tracks", results.append)
        self.assertEqual(self.http.requests[-1][1], ACCOUNTS + "/api/token")

    def test_second_resource_401_preserves_refresh_and_respects_cooldown(self):
        self.login()
        replies = []
        self.api.request("GET", "/me", replies.append)
        self.http.respond(HttpResult(error="unauthorized"))
        self.http.respond(HttpResult(data=oauth_response("user-library-read")))
        self.http.respond(HttpResult(error="unauthorized"))
        self.assertEqual(replies[-1].error, "unauthorized")
        self.assertTrue(self.file.load().restore)
        count = len(self.http.requests)
        self.api.request("GET", "/me", replies.append)
        self.assertEqual(len(self.http.requests), count)
        restored = self.new_session()
        self.assertTrue(restored.saved)
        restored.close()

    def test_scope_reduction_invalidates_inflight_results(self):
        scope = frozenset({"user-library-read"})
        self.login()
        first, second = [], []
        self.api.request("GET", "/me/tracks", first.append, scopes=scope)
        self.api.request("GET", "/me/playlists", second.append)
        self.http.respond(HttpResult(error="unauthorized"), index=2)
        self.http.respond(HttpResult(data=oauth_response()))
        self.assertEqual([item.error for item in first + second], ["stale", "stale"])
        self.http.respond(HttpResult(data={"items": []}), index=1)
        self.assertEqual(len(first), 1)
        self.api.request("GET", "/me/tracks", first.append, scopes=scope)
        self.assertEqual(first[-1].error, "insufficient_scope")

    def test_cancelled_write_and_changed_origin_are_checked_after_refresh(self):
        self.login(expires=2)
        results = []
        allowed = True
        self.api.request("PUT", "/me/library", results.append, before_send=lambda: allowed)
        cancel = self.api.request("PUT", "/me/player/play", results.append)
        self.assertEqual(len(self.http.requests), 2)
        allowed = False
        cancel()
        self.http.respond(HttpResult(data=oauth_response("user-library-read")))
        self.assertEqual([item.error for item in results], ["cancelled", "cancelled"])
        self.assertEqual(len(self.http.requests), 2)

    def test_reconciliation_does_not_join_a_read_started_before_write_finished(self):
        self.login()
        path = "/me/library/contains"
        before, after = [], []
        self.api.request("GET", path, before.append)
        self.api.request("PUT", "/me/library", lambda _: self.api.request("GET", path, after.append))
        self.http.respond(HttpResult(status=204), index=2)
        self.assertEqual(len(self.http.requests), 4)
        self.http.respond(HttpResult(data=[True]))
        self.http.respond(HttpResult(data=[False]), index=1)
        self.assertEqual(after[0].data, [True])
        self.assertEqual(before[0].data, [False])

    def test_api_limits_and_pagination(self):
        self.login()
        results = []
        path = "/me/tracks"
        self.api.pages(path, results.append)
        self.http.respond(HttpResult(data={"items": [1], "next": make_url(path, {"offset": 1})}))
        self.http.respond(HttpResult(data={"items": [2], "next": None}))
        self.assertEqual(results[0].data, [1, 2])
        self.api.pages(path, results.append)
        self.http.respond(HttpResult(data={"items": [], "next": "https://example.invalid/v1" + path}))
        self.assertEqual(results[-1].error, "invalid_response")
        self.api.request("GET", path, results.append)
        self.http.respond(HttpResult(error="rate_limited", retry_after=180))
        self.assertEqual(results[-1].error, "rate_limited")
        before = len(self.http.requests)
        self.api.request("GET", "/me/playlists", results.append)
        self.assertEqual(results[-1].error, "rate_limited")
        self.assertEqual(len(self.http.requests), before)
        with self.assertRaises(ValueError):
            next_query(make_url(path, {"x": 4}), path, {})
        with self.assertRaises(ValueError):
            make_url("/..", {})

    def test_cache_expires_even_without_new_requests(self):
        self.login()
        self.api.request("GET", "/albums/example", lambda _: None, cache_seconds=.01)
        self.http.respond(HttpResult(data={"type": "album"}))
        self.assertTrue(self.api.cache)
        spin(lambda: not self.api.cache)
        self.assertIsNone(self.api.cache_timer)

    def test_quota_failure_never_retries_even_with_short_retry_after(self):
        self.login()
        responses = []
        self.api.request("GET", "/me/tracks", responses.append)
        self.http.respond(HttpResult(error="quota_exceeded", retry_after=1))
        self.api.request("GET", "/me/playlists", responses.append)
        self.assertEqual([response.error for response in responses], ["quota_exceeded"] * 2)
        self.assertEqual(len(self.http.requests), 2)

    def test_short_retry_after_and_body_validation(self):
        self.login()
        results = []
        self.api.request("GET", "/me/tracks", results.append, validate=lambda data: isinstance(data, list))
        self.http.respond(HttpResult(error="rate_limited", retry_after=.1))
        self.assertEqual(len(self.http.requests), 2)
        spin(lambda: len(self.http.requests) == 3)
        self.http.respond(HttpResult(data={"error": "forma inesperada"}))
        self.assertEqual(results[-1].error, "invalid_response")

    def test_token_payload_validation(self):
        token = oauth_response()
        self.assertIsNotNone(Tokens.from_response(token))
        token["access_token"] = token["access_token"] + "\n"
        self.assertIsNone(Tokens.from_response(token))
