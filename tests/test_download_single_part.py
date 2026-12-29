"""Regression: a single-part release's asset name IS the tar name.

download_archive.py used to unlink every part after assembling, which deleted
the assembled tar itself for one-part releases (e.g. 2026-06-11) before
extraction. The extract step then failed with FileNotFoundError.
"""
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.adsblol import download_archive as da


class SinglePartReleaseTest(unittest.TestCase):
    def test_single_part_tar_survives_until_extraction(self):
        ds = "2026-06-11"
        tag = "v2026.06.11-planes-readsb-prod-0"
        name = f"{tag}.tar"
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            data = b'{"trace": []}'
            info = tarfile.TarInfo("traces/2026/06/11/trace_full_aabbcc.json")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        tar_bytes = buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manifests").mkdir(parents=True)
            (root / "manifests" / "release_inventory.json").write_text(json.dumps(
                {"days": {ds: {"preferred_pod": "prod", "pods": {"prod": {
                    "tag": tag,
                    "assets": [{"name": name, "url": "https://example.invalid/x",
                                "size": len(tar_bytes)}]}}}}}))

            def fake_download(url, dest, expected, token, retries=5):
                dest.write_bytes(tar_bytes)
                return len(tar_bytes)

            with patch.object(da, "download_part", fake_download), \
                    patch.object(da, "_gh_token", lambda: None), \
                    patch.object(da, "free_bytes", lambda p: 10**12), \
                    patch.object(sys, "argv", ["download_archive.py", "--date", ds,
                                               "--out", str(root), "--extract"]):
                rc = da.main()
            self.assertEqual(rc, 0)
            manifest = json.loads(
                (root / "manifests/downloads" / f"{ds}.json").read_text())
            self.assertEqual(manifest["status"], "ready")
            self.assertGreaterEqual(manifest["extract"]["files"], 1)


if __name__ == "__main__":
    unittest.main()
