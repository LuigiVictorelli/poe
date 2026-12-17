"""Offline tests by default. Run 'python test_artwork.py --live' for two real icons."""

from email.message import Message
from email.utils import formatdate
import hashlib
from importlib.util import find_spec
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import artwork
from artwork import Artwork, SITE


def pages(title, images=(), **fields):
    page = dict(ns=0, title=title, images=[dict(ns=6, title=f"File:{i}") for i in images])
    return json.dumps(dict(query=dict(pages=[page], **fields))).encode()


def metadata(title, png, **overrides):
    filename = f"{title} inventory icon.png"
    info = dict(width=3, height=2, size=len(png), mime="image/png",
                sha1=hashlib.sha1(png).hexdigest(),
                url=SITE + "/images/0/01/" + filename.replace(" ", "_"))
    info.update(overrides)
    page = dict(ns=6, title="File:" + filename, imageinfo=[info])
    return json.dumps(dict(query=dict(pages=[page]))).encode()


class Response(io.BytesIO):
    def __init__(self, data=b"", status=200, mime="application/json", **headers):
        super().__init__(data)
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = mime
        for k, v in headers.items():
            self.headers[k] = str(v)
        self.getheader = self.headers.get


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("artwork.HTTPSConnection"))
        self.conn = self.connect.return_value

    def get(self, response):
        self.conn.getresponse.return_value = response
        return artwork._get("/images/test.png", "image/png", monotonic() + 6)

    def test_fixed_host_timeout_and_user_agent(self):
        self.assertEqual(self.get(Response(b"abc", mime="image/png", **{"Content-Length": 3})), b"abc")
        self.assertEqual(self.connect.call_args.args, ("www.poe2wiki.net",))
        self.assertLessEqual(self.connect.call_args.kwargs["timeout"], 2)
        self.assertIn("GearCheck", self.conn.request.call_args.kwargs["headers"]["User-Agent"])

    def test_no_redirect_challenge_truncation_or_oversize(self):
        for response in (Response(status=302, Location=SITE + "/images/b.png"),
                         Response(b"challenge", mime="text/html"),
                         Response(b"x", mime="image/png", **{"Content-Length": 2}),
                         Response(b"x", mime="image/png", **{"Content-Length": 1024**2 + 1}),
                         Response(b"x" * (1024**2 + 1), mime="image/png")):
            with self.assertRaises(ValueError):
                self.get(response)
        self.assertEqual(self.connect.call_count, 5)

    def test_deadline_checked_while_streaming(self):
        with patch("artwork.monotonic", side_effect=[0, 0, 0, 0, 0, 2.1]):
            with self.assertRaises(TimeoutError):
                self.get(Response(b"x" * 300000, mime="image/png"))

    def test_no_network_without_pillow_or_with_unsafe_input(self):
        with TemporaryDirectory() as folder:
            worker = Artwork(Path(folder))
            try:
                for title in ("", "_", "Belt\n", "Item Class: Belts", "Goldrim|Other", "File:Belt",
                              "https://example.org", "//example.org", "www.example.org", "A\0B"):
                    self.assertIsNone(worker.request(title, "base").result(1))
                self.assertIsNone(worker.request("Belt", "unknown").result(1))
                with patch.dict(sys.modules, {"PIL": None}):
                    self.assertIsNone(worker.request("Plate Belt", "base").result(1))
                self.connect.assert_not_called()
            finally:
                worker.close()


@unittest.skipUnless(find_spec("PIL"), "Pillow is optional")
class ArtworkTest(unittest.TestCase):
    def setUp(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGBA", (3, 2), "red").save(buf, "PNG")
        self.png = buf.getvalue()
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.transport = artwork._get
        self.get = self.enterContext(patch("artwork._get"))
        self.worker = self.new_worker()

    def new_worker(self):
        worker = Artwork(self.folder)
        self.addCleanup(worker.close)
        return worker

    def request(self, title="Plate Belt", variant="base"):
        return self.worker.request(title, variant).result(2)

    def responses(self, title="Plate Belt"):
        return [pages(title, ["Felt Cap inventory icon.png", f"{title} skill icon.png",
                              f"{title} inventory icon.png"]), metadata(title, self.png), self.png]

    def test_normalization_redirects_continuation_and_exact_file(self):
        name = "Élan & O'Brien"
        first = json.loads(pages("Goldrim", ["Felt Cap inventory icon.png"],
                                 normalized=[{"from": name, "to": "Alias"}],
                                 redirects=[{"from": "Other", "to": "Wrong"}, {"from": "Alias", "to": "Goldrim"}]))
        first["continue"] = {"continue": "||", "imcontinue": "2|A"}
        second = json.loads(json.dumps(first))
        del second["continue"]
        second["query"]["pages"][0]["images"].append(dict(ns=6, title="File:Goldrim inventory icon.png"))
        self.get.side_effect = [json.dumps(first), json.dumps(second), metadata("Goldrim", self.png), self.png]
        art = self.request("  E\u0301lan_&_O'Brien  ", "unique")
        self.assertEqual(art, artwork.Art(self.png, SITE + "/wiki/Goldrim"))
        calls = self.get.call_args_list
        queries = [parse_qs(urlsplit(c.args[0]).query) for c in calls[:-1]]
        self.assertEqual(queries[0]["titles"], [name])
        self.assertEqual(queries[1]["imcontinue"], ["2|A"])
        self.assertEqual(queries[2]["titles"], ["File:Goldrim inventory icon.png"])
        self.assertEqual(queries[2]["iiprop"], ["url|mime|size|sha1"])
        self.assertEqual(calls[-1].args[0], "/images/0/01/Goldrim_inventory_icon.png")
        self.assertEqual(len({c.args[2] for c in calls}), 1)

    def test_cache_survives_restart_separates_variants_and_discards_corruption(self):
        self.get.side_effect = self.responses() * 3
        art = self.request()
        self.assertEqual(art.png, self.png)
        self.worker.close()
        self.worker = self.new_worker()
        self.assertEqual(self.request("Plate_Belt"), art)
        self.assertEqual(self.get.call_count, 3)
        entry, = self.folder.iterdir()
        entry.write_bytes(entry.read_bytes()[:-1])
        self.assertEqual(self.request(), art)
        self.assertEqual(self.get.call_count, 6)
        self.assertEqual(self.request(variant="gem"), art)
        self.assertEqual(self.get.call_count, 9)
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_miss_expires_after_an_hour(self):
        self.get.side_effect = [pages("Plate Belt", ["Other inventory icon.png"]), *self.responses()]
        with patch("artwork.time", return_value=100) as clock:
            self.assertIsNone(self.request())
            clock.return_value += 3599
            self.assertIsNone(self.request())
            self.assertEqual(self.get.call_count, 1)
            clock.return_value += 1
            self.assertEqual(self.request().png, self.png)

    def test_stale_fallback_during_backoff_then_retry_on_request(self):
        self.get.side_effect = [*self.responses(), TimeoutError(), *self.responses()]
        with patch("artwork.time", return_value=100) as clock, patch("artwork.monotonic", return_value=100) as timer:
            art = self.request()
            clock.return_value += 7 * 86400 - 1
            self.assertEqual(self.request(), art)
            self.assertEqual(self.get.call_count, 3)
            clock.return_value += 1
            self.assertEqual(self.request(), art)
            self.assertEqual(self.request(), art)
            self.assertEqual(self.get.call_count, 4)
            timer.return_value += 10
            self.assertEqual(self.request(), art)
            self.assertEqual(self.get.call_count, 7)

    def test_retry_after_covers_other_titles_and_accepts_http_dates(self):
        self.assertAlmostEqual(artwork._retry_seconds(formatdate(time() + 120, usegmt=True)), 120, delta=2)
        with patch("artwork.HTTPSConnection") as conn:
            conn.return_value.getresponse.side_effect = [
                Response(status=429, **{"Retry-After": 90}), Response(pages("Goldrim"))]
            self.get.side_effect = self.transport
            with patch("artwork.monotonic", return_value=100) as timer:
                self.assertIsNone(self.request())
                timer.return_value += 89
                self.assertIsNone(self.request("Goldrim", "unique"))
                self.assertEqual(conn.call_count, 1)
                timer.return_value += 1
                self.assertIsNone(self.request("Goldrim", "unique"))
                self.assertEqual(conn.call_count, 2)

    @patch("artwork.time", return_value=100)
    def test_lru_evicts_least_recently_used(self, clock):
        self.get.side_effect = sum((self.responses(name) for name in ("Alpha", "Bravo", "Delta")), [])
        self.request("Alpha")
        alpha, = self.folder.iterdir()
        self.request("Bravo")
        bravo, = set(self.folder.iterdir()) - {alpha}
        os.utime(alpha, (1, 1))
        os.utime(bravo, (2, 2))
        self.request("Alpha")
        with patch("artwork.CACHE_BYTES", 2 * alpha.stat().st_size):
            self.request("Delta")
        self.assertTrue(alpha.exists())
        self.assertFalse(bravo.exists())
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_untrusted_metadata_rejected_before_download(self):
        invalid = [dict(url=u + "/Plate_Belt_inventory_icon.png")
                   for u in ("http://www.poe2wiki.net/images", SITE + ":443/images",
                             SITE + ".evil.org/images", SITE + "/images/%2e%2e",
                             "https://u@www.poe2wiki.net/images", SITE + "/other")]
        invalid.append(dict(url=SITE + "/images/Other_inventory_icon.png"))
        invalid.extend([dict(mime="text/html"), dict(size=1024**2 + 1), dict(height=1025)])
        for fields in invalid:
            with self.subTest(fields=fields):
                self.get.reset_mock()
                self.get.side_effect = [self.responses()[0], metadata("Plate Belt", self.png, **fields)]
                self.assertIsNone(self.new_worker().request("Plate Belt", "base").result(2))
                self.assertEqual(self.get.call_count, 2)
        self.assertFalse(list(self.folder.iterdir()))

    def test_invalid_png_or_mismatched_metadata_is_never_cached(self):
        for png, fields in [(b"html", {}), (self.png[:30], {}), (self.png, dict(sha1="0" * 40)),
                            (self.png, dict(width=4)), (self.png, dict(size=len(self.png) + 1))]:
            self.get.side_effect = [self.responses()[0], metadata("Plate Belt", png, **fields), png]
            self.assertIsNone(self.new_worker().request("Plate Belt", "base").result(2))
            self.assertFalse(list(self.folder.iterdir()))

    def test_api_errors_and_ambiguous_or_wrong_pages_are_not_misses(self):
        for data in (b'{"error":{}}', b'<html>', pages("Wrong"), b'{"query":{"pages":[{},{}]}}',
                     b'{"query":{"pages":[{"title":"Plate Belt","ns":6}]}}'):
            self.get.return_value = data
            self.assertIsNone(self.new_worker().request("Plate Belt", "base").result(2))
            self.assertFalse(list(self.folder.iterdir()))

    def test_cache_write_failure_still_returns_validated_icon(self):
        self.get.side_effect = self.responses()
        with patch("artwork.write_atomic", side_effect=PermissionError):
            self.assertEqual(self.request().png, self.png)
        self.assertFalse(list(self.folder.iterdir()))

    def test_close_stops_followup_requests(self):
        def first(*args):
            self.worker.close()
            return self.responses()[0]

        self.get.side_effect = first
        self.assertIsNone(self.request())
        self.get.assert_called_once()

    def test_coalesced_bounded_queue_and_close(self):
        started, release = Event(), Event()

        def wait(*args):
            started.set()
            release.wait(2)
            raise TimeoutError

        self.get.side_effect = wait
        active = self.worker.request("Plate Belt", "base")
        try:
            self.assertTrue(started.wait(1))
            self.assertIs(self.worker.request(" Plate_Belt ", "base"), active)
            waiting = [self.worker.request(str(i), "gem") for i in range(7)]
            self.assertIsNone(self.worker.request("Extra", "gem").result(0))
            self.worker.close()
            self.assertTrue(all(f.cancelled() for f in waiting))
            self.assertIsNone(self.worker.request("Another", "base").result(0))
        finally:
            release.set()
        self.assertIsNone(active.result(2))
        self.get.assert_called_once()


def live():
    from PIL import Image

    with TemporaryDirectory() as folder:
        cases = [("Plate Belt", "base"), ("Ember Fusillade", "gem")]
        online = Artwork(Path(folder))
        try:
            icons = [online.request(*case).result(8) for case in cases]
        finally:
            online.close()
        offline = Artwork(Path(folder))
        try:
            with patch("artwork.HTTPSConnection") as network:
                for (title, variant), art in zip(cases, icons):
                    url = SITE + "/wiki/" + title.replace(" ", "_")
                    if not art or art.url != url or offline.request(title, variant).result(2) != art:
                        raise RuntimeError(f"Download or cache read failed for {title}")
                    with Image.open(io.BytesIO(art.png)) as image:
                        print(title, art.url, len(art.png), image.size, hashlib.sha1(art.png).hexdigest(), "cached")
                network.assert_not_called()
        finally:
            offline.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live()
    else:
        unittest.main()
