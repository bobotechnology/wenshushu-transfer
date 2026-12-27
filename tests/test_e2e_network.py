"""网络端到端测试，默认跳过（会真实上传和下载）。

启用：RUN_WSS_NETWORK=1 python3 -m unittest tests.test_e2e_network -v
"""
import hashlib
import os
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("RUN_WSS_NETWORK") == "1", "set RUN_WSS_NETWORK=1 to run")
class TestE2E(unittest.TestCase):
    def test_upload_random_file(self):
        from wss.upload import upload_file
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(os.urandom(600_000))  # 单片路径；改 3_000_000 可测多片
            path = f.name
        try:
            res = upload_file(path)
            self.assertTrue(res.public_url.startswith("https://"))
            self.assertGreaterEqual(res.file_count, 1)
            self.assertEqual(res.size, 600_000)
        finally:
            os.unlink(path)

    def test_upload_then_download_roundtrip(self):
        from wss.upload import upload_file
        from wss.download import download_share
        payload = os.urandom(64_000)
        src_md5 = hashlib.md5(payload).hexdigest()
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
            f.write(payload)
            path = f.name
        out_dir = tempfile.mkdtemp(prefix="wss_dl_")
        try:
            up = upload_file(path)
            self.assertGreaterEqual(up.file_count, 1)
            results = download_share(up.social_url, out_dir)
            self.assertEqual(len(results), 1)
            with open(results[0].path, "rb") as f:
                got = f.read()
            self.assertEqual(len(got), len(payload))
            self.assertEqual(hashlib.md5(got).hexdigest(), src_md5)
        finally:
            os.unlink(path)
            for root, _dirs, files in os.walk(out_dir):
                for fn in files:
                    os.unlink(os.path.join(root, fn))
            os.rmdir(out_dir)


if __name__ == "__main__":
    unittest.main()
