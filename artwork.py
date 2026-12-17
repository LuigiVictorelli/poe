"""Optional poe2wiki inventory icons. The caller supplies verified English titles."""

from concurrent.futures import Future
from contextlib import closing, suppress
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import hashlib
from http.client import HTTPSConnection
import io
import json
import os
from pathlib import Path
import re
from threading import Condition, Thread
from time import monotonic, time
import unicodedata
from urllib.parse import quote, unquote, urlencode, urlsplit

from live_build import write_atomic


HOST = "www.poe2wiki.net"
SITE = "https://" + HOST
HEADERS = {"User-Agent": "GearCheck/1.0 (https://github.com/LuigiVictorelli/poe)"}
MAX_BYTES = 1024 * 1024
CACHE_BYTES = 32 * MAX_BYTES
HOUR = 3600


@dataclass(frozen=True)
class Art:
    png: bytes
    url: str  # Canonical wiki page for attribution


def _title(value):
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError
    name = unicodedata.normalize("NFC", value.replace("_", " ").strip())
    if (name in ("", ".", "..") or len(name.encode()) > 255 or any(c in name for c in ":|/\\#[]{}<>")
            or name.casefold().startswith("www.")):
        raise ValueError
    return name


def _retry_seconds(value):
    if value.isdecimal():
        return int(value)
    return parsedate_to_datetime(value).timestamp() - time()


class _RateLimited(Exception):
    pass


def _remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _get(path, mime, deadline):
    # HTTPSConnection never follows redirects. Only a path goes to the fixed host.
    end = min(deadline, monotonic() + 2)
    with closing(HTTPSConnection(HOST, timeout=_remaining(end))) as conn:
        conn.request("GET", path, headers=HEADERS)
        conn.sock.settimeout(_remaining(end))
        with conn.getresponse() as response:
            if response.status == 429:
                raise _RateLimited(_retry_seconds(response.getheader("Retry-After", "60")))
            if response.status != 200 or response.headers.get_content_type() != mime:
                raise ValueError
            length = response.getheader("Content-Length")
            if length is not None:
                length = int(length)
                if not 0 < length <= MAX_BYTES:
                    raise ValueError
            body = bytearray()
            while len(body) < MAX_BYTES:
                if conn.sock:
                    conn.sock.settimeout(_remaining(end))
                chunk = response.read1(min(65536, MAX_BYTES - len(body)))
                _remaining(end)
                if not chunk:
                    break
                body.extend(chunk)
            if length is None and len(body) == MAX_BYTES:
                raise ValueError  # Unknown length, cannot prove EOF within the cap.
            if length is not None and len(body) != length:
                raise ValueError
            return bytes(body)


def _query(get, title, prop, **params):
    query = dict(action="query", format="json", formatversion=2, redirects=1,
                 titles=title, prop=prop, **params)
    data = json.loads(get("/w/api.php?" + urlencode(query), "application/json"))
    if "error" in data or "warnings" in data:
        raise ValueError
    result = data["query"]
    page, = result["pages"]
    for field in ("normalized", "redirects"):
        rows = result.get(field, [])
        aliases = {row["from"]: row["to"] for row in rows}
        if len(aliases) != len(rows):
            raise ValueError
        seen = set()
        while title in aliases:
            if title in seen:
                raise ValueError
            seen.add(title)
            title = aliases[title]
    if page["title"] != title or "invalid" in page:
        raise ValueError
    return page, data.get("continue")


def _filename(name):
    return f"File:{name} inventory icon.png"


def _resolve(get, title):
    params = {}
    canonical = None
    while True:
        page, more = _query(get, title, "images", imlimit=500, **params)
        if page["ns"] != 0 or (canonical and canonical != page["title"]):
            raise ValueError
        if "missing" in page:
            return None
        canonical = _title(page["title"])
        filename = _filename(canonical)
        if any(i["ns"] == 6 and i["title"] == filename for i in page.get("images", [])):
            break
        if not more:
            return None
        if params.get("imcontinue") == more["imcontinue"]:
            raise ValueError
        params = {"continue": more["continue"], "imcontinue": more["imcontinue"]}

    page, _ = _query(get, filename, "imageinfo", iiprop="url|mime|size|sha1")
    if page["ns"] != 6 or page["title"] != filename:
        raise ValueError
    info, = page["imageinfo"]
    url = urlsplit(info["url"])
    path = unquote(url.path)
    if (url.scheme != "https" or url.netloc != HOST or not url.path.startswith("/images/")
            or url.query or url.fragment or "\\" in path or ".." in path.split("/")
            or path.rsplit("/", 1)[-1].replace("_", " ") != filename.removeprefix("File:")
            or info["mime"] != "image/png" or not 0 < info["size"] <= MAX_BYTES
            or not 0 < info["width"] <= 1024 or not 0 < info["height"] <= 1024):
        raise ValueError
    png = get(url.path, "image/png")
    return dict(title=canonical, file=filename, sha1=info["sha1"], size=info["size"],
                width=info["width"], height=info["height"]), png


def _decode(meta, png):
    from PIL import Image

    name = _title(meta["title"])
    if (meta["file"] != _filename(name) or len(png) != meta["size"] or len(png) > MAX_BYTES
            or not png.startswith(b"\x89PNG\r\n\x1a\n") or hashlib.sha1(png).hexdigest() != meta["sha1"]):
        raise ValueError
    with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
        if image.size != (meta["width"], meta["height"]) or max(image.size) > 1024:
            raise ValueError
        image.verify()
    with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
        image.load()
    return Art(png, SITE + "/wiki/" + quote(name.replace(" ", "_")))


def _cached(path):
    # One atomic entry holds the timestamp, file metadata and raw PNG. mtime tracks use.
    try:
        with path.open("rb") as entry:
            line = entry.readline(4096)
            png = entry.read(MAX_BYTES + 1)
    except OSError:
        return False, None
    try:
        header = json.loads(line)
        age = time() - header["saved"]
        if not 0 <= age < float("inf") or header["key"] != path.stem:
            raise ValueError
        if header["icon"] is None and not png:
            art, lifetime = None, HOUR
        else:
            art, lifetime = _decode(header["icon"], png), 7 * 24 * HOUR
    except Exception:
        with suppress(OSError):
            path.unlink()
        return False, None
    with suppress(OSError):
        os.utime(path)
    return age < lifetime, art


def _save(path, meta, png):
    header = dict(key=path.stem, saved=time(), icon=meta)
    write_atomic(path, json.dumps(header).encode() + b"\n" + png)
    files = [(p.stat(), p) for p in path.parent.glob("*.art") if re.fullmatch("[0-9a-f]{64}", p.stem)]
    total = sum(stat.st_size for stat, _ in files)
    for stat, entry in sorted(files, key=lambda row: row[0].st_mtime_ns):
        if total <= CACHE_BYTES:
            break
        entry.unlink()
        total -= stat.st_size


class Artwork:
    """One worker per overlay. Never perform HTTP, disk I/O or decoding on Tk."""

    def __init__(self, cache_dir: Path):
        self.cache = cache_dir
        self.pending = {}
        self.condition = Condition()
        self.closed = False
        self.retry_at = 0
        Thread(target=self._work, name="poe2wiki", daemon=True).start()

    def request(self, title: str, variant: str) -> Future[Art | None]:
        future = Future()
        try:
            name = _title(title)
        except ValueError:
            future.set_result(None)
            return future
        with self.condition:
            key = (name, variant)
            if key in self.pending:
                return self.pending[key]
            if self.closed or len(self.pending) >= 8 or variant not in ("base", "unique", "gem"):
                future.set_result(None)
                return future
            self.pending[key] = future
            self.condition.notify()
        return future

    def close(self):
        with self.condition:
            self.closed = True
            waiting = list(self.pending.values())
            self.pending.clear()
            self.condition.notify()
        for future in waiting:
            future.cancel()

    def _work(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending)
                if self.closed:
                    return
                key, future = next(iter(self.pending.items()))
            running = future.set_running_or_notify_cancel()
            art = None
            if running:
                with suppress(Exception):
                    art = self._load(*key)
            with self.condition:
                self.pending.pop(key, None)
            if running:
                future.set_result(art)

    def _load(self, name, variant):
        from PIL import Image  # Check the optional dependency before contacting the wiki.

        key = hashlib.sha256(f"{SITE}\nen\n{name}\n{variant}\nv1".encode()).hexdigest()
        path = self.cache / (key + ".art")
        fresh, previous = _cached(path)
        if fresh or monotonic() < self.retry_at:
            return previous
        deadline = monotonic() + 6

        def get(path, mime):
            if self.closed:
                raise InterruptedError
            return _get(path, mime, deadline)

        try:
            meta, png = _resolve(get, name) or (None, b"")
            art = _decode(meta, png) if meta else None
            _remaining(deadline)
        except _RateLimited as error:
            self.retry_at = monotonic() + max(1, error.args[0])
            return previous
        except Exception:
            self.retry_at = monotonic() + 10
            return previous
        with suppress(OSError):
            _save(path, meta, png)
        return art
