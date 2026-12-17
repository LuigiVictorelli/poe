import base64
import ctypes as c
from dataclasses import dataclass
import hashlib
from http.client import HTTPException, HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
from time import monotonic, time
from urllib.parse import parse_qs, quote, urlencode, urlsplit
import xml.etree.ElementTree as ET

from live_build import write_atomic


SCOPE = "account:profile account:leagues account:characters account:trade"


class ApiError(Exception):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True, repr=False)
class Tokens:
    access: str
    refresh: str
    expires: int


def settings_path():
    documents = c.create_unicode_buffer(260)
    if c.windll.shell32.SHGetFolderPathW(None, 5, None, 0, documents):
        raise ApiError("Cannot locate Documents.")
    return Path(documents.value) / "Path of Building (PoE2)/Settings.xml"


def protect(data, *, decrypt=False):
    """Protect Gear Check's token cache with Windows DPAPI for the current user."""
    class Blob(c.Structure):
        _fields_ = [("size", c.c_ulong), ("data", c.c_void_p)]

    source = c.create_string_buffer(data)
    blob = Blob(len(data), c.addressof(source))
    out = Blob()
    crypt = c.windll.crypt32
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not transform(c.byref(blob), None, None, None, None, 1, c.byref(out)):
        raise OSError("Cannot open the local token cache.")
    try:
        return c.string_at(out.data, out.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(out.data))


def saved_tokens(settings, cache):
    try:
        yield Tokens(*json.loads(protect(cache.read_bytes(), decrypt=True)))
    except (OSError, ValueError, TypeError):
        pass
    try:
        accounts = ET.parse(settings).find("Accounts")
        if accounts is not None and accounts.get("lastToken"):
            expiry = accounts.get("tokenExpiry", "")
            yield Tokens(accounts.get("lastToken"), accounts.get("lastRefreshToken", ""),
                         int(float(expiry)) if expiry not in ("", "nil") else 0)
    except (OSError, ET.ParseError, ValueError, OverflowError):
        pass


class Loopback(HTTPServer):
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        pass


def authorize():
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    code = None

    class Callback(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            nonlocal code
            query = parse_qs(urlsplit(self.path).query)
            if query.get("state") != [state]:
                self.send_error(400)
                return
            code = query.get("code", [""])[0]
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Return to Gear Check. You can close this tab.")

    for port in (49082, 49083, 49084):
        try:
            server = Loopback(("127.0.0.1", port), Callback)
            break
        except OSError:
            continue
    else:
        raise ApiError("PoB2 login ports are busy.")
    with server:
        redirect = f"http://localhost:{port}"
        query = urlencode(dict(client_id="pob", response_type="code", scope=SCOPE, state=state,
                               code_challenge=challenge, code_challenge_method="S256", redirect_uri=redirect))
        os.startfile("https://www.pathofexile.com/oauth/authorize?" + query)
        deadline = monotonic() + 90
        while code is None and (remaining := deadline - monotonic()) > 0:
            server.timeout = remaining
            server.handle_request()
    if not code:
        raise ApiError("Login cancelled. Click Refresh.", retry_after=None)
    return dict(grant_type="authorization_code", code=code, code_verifier=verifier,
                redirect_uri=redirect, scope=SCOPE)


def request(*, grant=None, name=None, token=None):
    headers = {"User-Agent": "OAuth pob/0.26.0 (Gear Check)"}
    if grant:
        host, method, path = "www.pathofexile.com", "POST", "/oauth/token"
        body = urlencode(dict(client_id="pob", **grant))
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        host, method, path = "api.pathofexile.com", "GET", "/character/poe2/" + quote(name, safe="")
        body = None
        headers["Authorization"] = "Bearer " + token
    connection = HTTPSConnection(host, timeout=15)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        if response.status == 401 or (grant and response.status == 400):
            return None
        if response.status == 429:
            retry = response.getheader("Retry-After", "")
            raise ApiError("PoE2 rate limit.", int(retry) if retry.isdecimal() else 60)
        if response.status == 404:
            raise ApiError("Character not found.", retry_after=None)
        if response.status != 200:
            raise ApiError(f"PoE2 request failed ({response.status}).")
        return json.loads(response.read())
    finally:
        connection.close()


def access_tokens(settings, cache, interactive):
    def exchange(grant):
        reply = request(grant=grant)
        if reply:
            tokens = Tokens(reply["access_token"], reply.get("refresh_token") or grant["refresh_token"],
                            int(time()) + int(reply["expires_in"]))
            write_atomic(cache, protect(json.dumps([tokens.access, tokens.refresh, tokens.expires]).encode()))
            yield tokens.access

    for tokens in sorted(saved_tokens(settings, cache), key=lambda t: t.expires, reverse=True):
        if not tokens.expires or tokens.expires > time() + 30:
            yield tokens.access
        if tokens.refresh:
            yield from exchange(dict(grant_type="refresh_token", refresh_token=tokens.refresh))
    if interactive:
        yield from exchange(authorize())


def download(name, settings, cache, *, interactive):
    try:
        for token in access_tokens(settings, cache, interactive):
            reply = request(name=name, token=token)
            if reply is not None:
                character = reply["character"]
                if character["name"].casefold() != name.casefold():
                    raise ApiError("Wrong character returned.")
                return character
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
        raise ApiError("PoE2 sync failed. Click Refresh.") from None
    raise ApiError("Login needed. Click Refresh.", retry_after=None)
