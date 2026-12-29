"""Umzugsdatei: Format, Fälschungen, Abbruch und Umgang mit openssl."""

import io
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401
sys.path.insert(0, str(ROOT / "app"))

import umzugbox  # noqa: E402

PASSWORD = "ABCDEFGHJK" * 2
META = b'{"v": 1}'
NTS = b"kasten" * 20
DATA = bytes(range(256)) * 3000   # mehr als ein Teilstück


def children() -> list[str]:
    out = []
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            name, rest = path.read_text().split("(", 1)[1].rsplit(")", 1)
        except (OSError, IndexError):
            continue
        if name == "openssl" and int(rest.split()[1]) == os.getpid():
            out.append(path.parent.name)
    return out


class BoxCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ntpgui-umzugbox-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "datei")
        self.addCleanup(lambda: self.assertEqual(children(), []))

    def sealed(self, meta=META, nts=NTS, data=DATA) -> bytes:
        size, chunks = umzugbox.seal_move(PASSWORD, meta, nts, io.BytesIO(data), len(data))
        blob = b"".join(chunks)
        self.assertEqual(len(blob), size)
        return blob

    def write(self, blob: bytes) -> str:
        Path(self.path).write_bytes(blob)
        return self.path

    def assert_refused(self, blob: bytes, code: str, password=PASSWORD):
        with mock.patch.object(umzugbox, "_openssl", side_effect=AssertionError("openssl vor der Prüfung")):
            with self.assertRaises(umzugbox.BoxError) as caught, umzugbox.open_move(password, self.write(blob)):
                self.fail("geöffnet")
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn(password, str(caught.exception))


class RoundTripTest(BoxCase):
    def test_round_trip(self):
        for nts in (NTS, b""):
            blob = self.sealed(nts=nts)
            self.assertEqual(blob[:13], b"NTPGUI-UMZUG\x01")
            self.assertNotIn(META, blob)
            with umzugbox.open_move(PASSWORD, self.write(blob)) as box:
                self.assertEqual((box.meta, box.nts, box.backup_len), (META, nts, len(DATA)))
                self.assertEqual(box.backup.read(), DATA)

    def test_input_with_spaces_and_dashes(self):
        with umzugbox.open_move(" abcde-fghjk abcde–fghjk ", self.write(self.sealed())) as box:
            self.assertEqual(box.meta, META)

    def test_two_files_never_alike(self):
        self.assertNotEqual(self.sealed()[umzugbox.HEAD:200], self.sealed()[umzugbox.HEAD:200])

    def test_secret_form(self):
        made = umzugbox.new_secret()
        self.assertEqual(umzugbox.clean_secret(umzugbox.grouped(made)), made)
        for bad in (None, 5, "", "kurz", PASSWORD + "A", PASSWORD[:-1] + "0", PASSWORD[:-1] + "ß", "A-" * 200):
            with self.subTest(bad=bad), self.assertRaises(umzugbox.BoxError) as caught:
                umzugbox.clean_secret(bad)
            self.assertEqual(caught.exception.code, "secret")

    def test_stopping_early_leaves_no_openssl(self):
        big = os.urandom(8 << 20)
        with umzugbox.open_move(PASSWORD, self.write(self.sealed(data=big))) as box:
            box.backup.read(10)
        self.assertEqual(children(), [])
        _size, chunks = umzugbox.seal_move(PASSWORD, META, b"", io.BytesIO(big), len(big))
        next(chunks), next(chunks)
        chunks.close()
        self.assertEqual(children(), [])


class ForgeryTest(BoxCase):
    def test_flipped_bits_everywhere(self):
        blob = self.sealed()
        size = len(blob)
        spots = {0: "foreign", 12: "foreign", 20: "foreign", 31: "foreign", 32: "wrong", 47: "wrong", 48: "wrong",
                 56: "wrong", 63: "wrong", 64: "wrong", 72: "wrong", 80: "wrong", 90: "wrong", 200: "wrong",
                 size // 2: "wrong", size - 33: "wrong", size - 32: "wrong", size - 1: "wrong"}
        for at, code in spots.items():
            with self.subTest(at=at):
                bad = bytearray(blob)
                bad[at] ^= 1 if at != 12 else 0x01
                self.assert_refused(bytes(bad), code)

    def test_truncated_extended_and_wrong_password(self):
        blob = self.sealed()
        for cut in (len(blob) - 1, len(blob) - 32, 200, 96, 95, 48):
            with self.subTest(cut=cut):
                self.assert_refused(blob[:cut], "wrong")
        for cut in (31, 5, 0):
            self.assert_refused(blob[:cut], "foreign")
        self.assert_refused(blob + b"x", "wrong")
        self.assert_refused(blob, "wrong", password=PASSWORD[:-1] + "M")

    def test_other_files_are_named(self):
        self.assert_refused(b"\x1f\x8b" + b"x" * 500, "backup")
        self.assert_refused(b"PK\x03\x04" + b"x" * 500, "foreign")
        self.assert_refused(b"NTPGUI-UMZUG\x02" + b"\0" * 500, "newer")
        self.assert_refused(umzugbox.seal_small(PASSWORD, umzugbox.NTS_MAGIC, b"x" * 300), "foreign")

    def with_lengths(self, *lengths, body=META + NTS + DATA) -> bytes:
        return b"".join(umzugbox.seal(PASSWORD, umzugbox.MOVE_MAGIC, [umzugbox.LENGTHS.pack(*lengths), body]))

    def test_lengths_must_fill_the_content(self):
        meta, nts, data = len(META), len(NTS), len(DATA)
        for lengths in ((meta, nts, data - 1), (meta, nts, data + 1), (meta + 1, nts, data), (0, nts + meta, data),
                        (meta, nts + data, 0), (umzugbox.MAX_META + 1, 0, 5), (meta, umzugbox.MAX_NTS + 1, 5),
                        (meta, nts, 2 ** 64 - 1)):
            with self.subTest(lengths=lengths):
                with self.assertRaises(umzugbox.BoxError) as caught:
                    with umzugbox.open_move(PASSWORD, self.write(self.with_lengths(*lengths))):
                        self.fail("geöffnet")
                self.assertEqual(caught.exception.code, "wrong")
        with umzugbox.open_move(PASSWORD, self.write(self.with_lengths(meta, nts, data))) as box:
            self.assertEqual(box.backup.read(), DATA)

    def test_oversize_is_not_written(self):
        for meta, nts, data in ((b"x" * (umzugbox.MAX_META + 1), b"", b"x"), (b"", b"", b"x"), (META, b"", b""),
                                (META, b"x" * (umzugbox.MAX_NTS + 1), b"x")):
            with self.assertRaises(umzugbox.BoxError) as caught:
                umzugbox.seal_move(PASSWORD, meta, nts, io.BytesIO(data), len(data))
            self.assertEqual(caught.exception.code, "size")


class SourceErrorTest(BoxCase):
    def collect(self, chunks) -> bytes:
        out = []
        with self.assertRaises(umzugbox.BoxError) as caught:
            for chunk in chunks:
                out.append(chunk)
        self.assertEqual(caught.exception.code, "source")
        return b"".join(out)

    def test_failing_source_gives_no_valid_file(self):
        class Broken(io.BytesIO):
            def read(self, size=-1):
                if self.tell() > 300_000:
                    raise OSError(5, "Lesefehler")
                return super().read(size)
        for source, length in ((Broken(DATA), len(DATA)), (io.BytesIO(DATA[:-1]), len(DATA))):
            size, chunks = umzugbox.seal_move(PASSWORD, META, NTS, source, length)
            blob = self.collect(chunks)
            self.assertLess(len(blob), size)
            self.assert_refused(blob, "wrong")
        self.assertEqual(children(), [])

    def test_no_thread_leaves_no_openssl(self):
        """Ist kein Thread mehr frei, endet auch das schon gestartete openssl."""
        real, started = subprocess.Popen, []

        def popen(*args, **kwargs):
            started.append(real(*args, **kwargs))
            return started[-1]
        with mock.patch.object(umzugbox.subprocess, "Popen", side_effect=popen), \
                mock.patch.object(umzugbox.threading.Thread, "start", side_effect=RuntimeError("can't start new thread")):
            with self.assertRaises(RuntimeError):
                b"".join(umzugbox.seal_move(PASSWORD, b"{}", b"", io.BytesIO(b"x" * 100), 100)[1])
        self.assertTrue(started)
        for proc in started:
            self.assertIsNotNone(proc.returncode)
            self.assertTrue(proc.stdin.closed and proc.stdout.closed)

    def test_failing_openssl_gives_no_valid_file(self):
        for tool in ("/bin/false", "/gibt/es/nicht"):
            with mock.patch.object(umzugbox, "OPENSSL", tool):
                _size, chunks = umzugbox.seal_move(PASSWORD, META, NTS, io.BytesIO(DATA), len(DATA))
                with self.assertRaises(umzugbox.BoxError):
                    list(chunks)


class SecretsTest(BoxCase):
    def test_nothing_in_arguments_or_environment(self):
        seen, real = [], subprocess.Popen

        def popen(args, **kwargs):
            seen.append((list(args), dict(kwargs["env"])))
            return real(args, **kwargs)
        keys, real_keys = [], umzugbox._keys

        def derive(*args):
            keys.extend(real_keys(*args))
            return tuple(keys[-2:])
        with mock.patch.object(umzugbox.subprocess, "Popen", side_effect=popen), \
                mock.patch.object(umzugbox, "_keys", side_effect=derive):
            with umzugbox.open_move(PASSWORD, self.write(self.sealed())) as box:
                box.backup.read()
        self.assertEqual(len(seen), 2)
        for args, env in seen:
            self.assertEqual(set(env), {"PATH", "LC_ALL", "OPENSSL_CONF"})
            text = " ".join(args) + repr(env)
            self.assertNotIn(PASSWORD, text)
            for key in keys:
                self.assertNotIn(key.hex(), text)

    def test_one_derivation_at_a_time(self):
        running, most, real = [0], [0], umzugbox.hashlib.scrypt

        def scrypt(*args, **kwargs):
            running[0] += 1
            most[0] = max(most[0], running[0])
            try:
                return real(*args, **kwargs)
            finally:
                running[0] -= 1
        with mock.patch.object(umzugbox.hashlib, "scrypt", side_effect=scrypt):
            threads = [threading.Thread(target=umzugbox._keys, args=(PASSWORD, b"\0" * 48)) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(most[0], 1)


class SmallBoxTest(BoxCase):
    def test_round_trip_and_wrong_code(self):
        box = umzugbox.seal_small(PASSWORD, umzugbox.NTS_MAGIC, b"stelle" * 500)
        self.assertEqual(umzugbox.open_small(PASSWORD, umzugbox.NTS_MAGIC, box), b"stelle" * 500)
        with mock.patch.object(umzugbox, "_openssl", side_effect=AssertionError("nur prüfen")):
            umzugbox.check_small(PASSWORD, umzugbox.NTS_MAGIC, box)
            for code, blob in ((PASSWORD[:-1] + "M", box), (PASSWORD, box[:-1]), (PASSWORD, box + b"x")):
                with self.assertRaises(umzugbox.BoxError) as caught:
                    umzugbox.open_small(code, umzugbox.NTS_MAGIC, blob)
                self.assertEqual(caught.exception.code, "wrong")

    def test_too_large(self):
        with self.assertRaises(umzugbox.BoxError):
            umzugbox.seal_small(PASSWORD, umzugbox.NTS_MAGIC, b"x" * umzugbox.MAX_NTS)
        with self.assertRaises(umzugbox.BoxError):
            umzugbox.check_small(PASSWORD, umzugbox.NTS_MAGIC, b"x" * (umzugbox.MAX_NTS + 1))


if __name__ == "__main__":
    unittest.main()
