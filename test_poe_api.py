import base64
from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import tempfile
from time import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from poe_api import ApiError, download


def response(status, **data):
    return Mock(status=status, read=lambda: json.dumps(data).encode())


class PoEApiTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = folder / "Settings.xml"
        self.cache = folder / "cache.bin"
        self.connection = self.enterContext(patch("poe_api.HTTPSConnection")).return_value
        self.browser = self.enterContext(patch("poe_api.os.startfile"))
        self.server = self.enterContext(patch("poe_api.Loopback"))
        self.character = response(200, character={"name": "Éxample", "level": 43})

    def get(self, *responses, interactive=False):
        self.connection.getresponse.side_effect = responses
        return download("Éxample", self.settings, self.cache, interactive=interactive)

    def save(self, expiry):
        self.settings.write_text('<PathOfBuilding2><Accounts lastToken="old" lastRefreshToken="rotate" '
                                 f'tokenExpiry="{expiry}"/></PathOfBuilding2>')
        return self.settings.read_bytes()

    def test_use_saved_login_and_retry_a_401_once_with_rotated_credentials(self):
        before = self.save(int(time()) + 600)
        rotated = response(200, access_token="new-access", refresh_token="new-refresh", expires_in=3600)
        self.assertEqual(self.get(response(401), rotated, self.character)["level"], 43)
        first, refresh, retry = self.connection.request.call_args_list
        self.assertEqual(first.args[:2], ("GET", "/character/poe2/%C3%89xample"))
        self.assertEqual(first.args[3]["Authorization"], "Bearer old")
        self.assertEqual(refresh.args[:2], ("POST", "/oauth/token"))
        self.assertEqual(parse_qs(refresh.args[2]), dict(client_id=["pob"], grant_type=["refresh_token"],
                                                        refresh_token=["rotate"]))
        self.assertEqual(retry.args[3]["Authorization"], "Bearer new-access")
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertNotIn(b"new-", self.cache.read_bytes())
        self.assertEqual(self.get(self.character)["level"], 43)
        self.assertEqual(self.connection.request.call_args.args[3]["Authorization"], "Bearer new-access")
        self.browser.assert_not_called()

    def test_expired_login_refreshes_before_reading_character(self):
        self.save(1)
        self.get(response(200, access_token="new", expires_in=3600), self.character)
        self.assertEqual(self.connection.request.call_args_list[0].args[:2], ("POST", "/oauth/token"))

    def test_newer_pob_login_precedes_cached_tokens(self):
        self.save(1)
        self.get(response(200, access_token="cached", refresh_token="cached-refresh", expires_in=3600),
                 self.character)
        self.save("4102444800.0")
        self.get(self.character)
        self.assertEqual(self.connection.request.call_args.args[3]["Authorization"], "Bearer old")

    def test_login_validates_state_and_uses_pkce_without_logging_the_code(self):
        def redirect():
            address, handler = self.server.call_args.args
            self.assertEqual(address, ("127.0.0.1", 49082))
            url = self.browser.call_args.args[0]
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["client_id"], ["pob"])
            self.assertEqual(query["redirect_uri"], ["http://localhost:49082"])
            for state, code, status in (("wrong", "ignore", b"400"), (query["state"][0], "pass", b"200")):
                client = Mock()
                request = f"GET /?state={state}&code={code} HTTP/1.0\r\n\r\n"
                client.makefile.return_value = io.BytesIO(request.encode())
                handler(client, address, self.server.return_value)
                self.assertIn(status, client.sendall.call_args_list[0].args[0])

        self.server.return_value.handle_request.side_effect = redirect
        with redirect_stderr(io.StringIO()) as errors:
            self.get(response(200, access_token="access", refresh_token="refresh", expires_in=3600),
                     self.character, interactive=True)
        self.assertEqual(errors.getvalue(), "")
        form = parse_qs(self.connection.request.call_args_list[0].args[2])
        self.assertEqual(form["code"], ["pass"])
        url = self.browser.call_args.args[0]
        verifier = form["code_verifier"][0]
        self.assertNotIn(verifier, url)
        self.assertNotIn("code=pass", url)
        digest = hashlib.sha256(verifier.encode()).digest()
        self.assertEqual(parse_qs(urlsplit(url).query)["code_challenge"],
                         [base64.urlsafe_b64encode(digest).decode().rstrip("=")])

    def test_failed_refresh_on_automatic_update_never_opens_a_browser(self):
        self.save(1)
        with self.assertRaises(ApiError):
            self.get(response(400, error="expired"))
        self.browser.assert_not_called()
        self.server.assert_not_called()

    def test_error_redaction_and_rate_limits(self):
        self.save(4102444800)
        with self.assertRaises(ApiError) as error:
            self.get(OSError("private payload"))
        self.assertNotIn("private", str(error.exception))
        limited = response(429)
        limited.getheader.return_value = "120"
        with self.assertRaises(ApiError) as error:
            self.get(limited)
        self.assertEqual(error.exception.retry_after, 120)
        with self.assertRaises(ApiError):
            self.get(response(200, character={"name": "Wrong"}))
