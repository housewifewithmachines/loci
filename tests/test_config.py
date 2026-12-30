from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace

from loci.config import load_config, proof_matches
from loci.proof import store


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="loci-config-")
        self.base = Path(self.temporary.name)
        self.root = self.base / "root"
        self.root.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, **changes):
        value = {
            "schema": 1, "data_dir": str(self.base / "data"), "allowed_hosts": ["127.0.0.1"],
            "access": "open", "listen": {"host": "127.0.0.1", "port": 0},
            "roots": [{"id": "test", "label": "Test", "path": str(self.root), "writable": True}],
        }
        value.update(changes)
        path = self.base / "config.json"
        path.write_text(json.dumps(value))
        return path

    def test_missing_path_is_an_explicit_error(self):
        old = os.environ.pop("LOCI_CONFIG", None)
        try:
            with self.assertRaises(ValueError):
                load_config()
        finally:
            if old is not None:
                os.environ["LOCI_CONFIG"] = old

    def test_insecure_mode_requires_explicit_environment(self):
        old = os.environ.pop("LOCI_ALLOW_INSECURE", None)
        try:
            with self.assertRaises(ValueError):
                load_config(self.write())
        finally:
            if old is not None:
                os.environ["LOCI_ALLOW_INSECURE"] = old

    def test_non_loopback_tcp_is_refused(self):
        os.environ["LOCI_ALLOW_INSECURE"] = "yes"
        with self.assertRaises(ValueError):
            load_config(self.write(listen={"host": "0.0.0.0", "port": 8000}))

    def test_data_directory_inside_root_is_not_created(self):
        os.environ["LOCI_ALLOW_INSECURE"] = "yes"
        inside = self.root / "metadata"
        with self.assertRaises(ValueError):
            load_config(self.write(data_dir=str(inside)))
        self.assertFalse(inside.exists())

    def test_links_stay_on_this_address(self):
        os.environ["LOCI_ALLOW_INSECURE"] = "yes"
        self.assertEqual(load_config(self.write()).links, ())
        config = load_config(self.write(links=[{"label": "Recipes", "path": "/recipes/"}]))
        self.assertEqual(config.links, (("Recipes", "/recipes/"),))
        for path in ("//elsewhere.example/", "https://elsewhere.example/", "javascript:alert(1)", "/", "/a/../b", "/a?b", ""):
            with self.subTest(path=path), self.assertRaises(ValueError):
                load_config(self.write(links=[{"label": "x", "path": path}]))
        with self.assertRaises(ValueError):
            load_config(self.write(links={"label": "x", "path": "/x/"}))

    def test_unknown_schema_is_refused(self):
        with self.assertRaises(ValueError):
            load_config(self.write(schema=2))

    def test_proof_file_rotation_takes_effect_without_restart(self):
        os.environ["LOCI_ALLOW_INSECURE"] = "yes"
        config = load_config(self.write())
        proof_file = self.base / "proof.sha256"
        config = replace(config, proof_sha256=None, proof_file=proof_file)
        store(proof_file, hashlib.sha256(b"first").hexdigest())
        self.assertTrue(proof_matches(config, "first"))
        store(proof_file, hashlib.sha256(b"second").hexdigest())
        self.assertFalse(proof_matches(config, "first"))
        self.assertTrue(proof_matches(config, "second"))

    def test_access_must_be_chosen(self):
        for value in (None, {}, {"sha256": "short"}, "proxy", {"sha256": "a" * 64, "header": "not a header"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                load_config(self.write(access=value))

    def test_a_missing_proof_file_lets_nobody_in(self):
        config = load_config(self.write(access={"sha256_file": str(self.base / "absent")}))
        self.assertFalse(proof_matches(config, "anything"))
        self.assertFalse(proof_matches(config, None))

    def test_a_misspelled_exclusion_stops_the_start(self):
        os.environ["LOCI_ALLOW_INSECURE"] = "yes"
        root = {"id": "test", "label": "Test", "path": str(self.root), "writable": True}
        (self.root / "Private").mkdir()
        self.assertEqual(load_config(self.write(roots=[{**root, "exclude": ["Private"]}])).roots["test"].exclude, {"Private"})
        for wrong in ("Privte", "../root/Private", "/Private"):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                load_config(self.write(roots=[{**root, "exclude": [wrong]}]))


if __name__ == "__main__":
    unittest.main()
