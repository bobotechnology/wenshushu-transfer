"""签名测试向量，来自 Lightpanda 页面运行时 window.gp.a 的实测结果，纯离线运行。"""
import unittest

try:  # acode 依赖 pycryptodome；缺失时仅跳过依赖 DES 的用例
    from Crypto.Cipher import DES as _DES  # noqa: F401
    _HAS_CRYPTO = True
except ImportError:  # pragma: no cover
    _HAS_CRYPTO = False

from wss.sign import acode, basex_encode, derive_des_key, ALPHABET


class TestDeriveKey(unittest.TestCase):
    def test_dual_index(self):
        # ts=1700000000: 末5位"00000"逐字符回索引 n[0]='1' → "11111"+"000"
        self.assertEqual(derive_des_key(1700000000), b"11111000")

    def test_dual_index_2(self):
        # "1797738244": n[4]='7',n[4]='7',n[2]='9',n[8]='4',n[3]='7' → "77947000"
        self.assertEqual(derive_des_key(1797738244), b"77947000")

    def test_short_ts_rejected(self):
        with self.assertRaises(ValueError):
            derive_des_key(12345)


class TestBasex(unittest.TestCase):
    def test_known_vector(self):
        # 与页面内 base-x(自定义表) 输出逐字节一致（运行时抓取）
        md5hex = "0648bc775013a3d32fc0dff3358dedbf"
        self.assertEqual(
            basex_encode(md5hex.encode("ascii")),
            "4FCWT9QU16KpKqkZa2oeUPrmpgDFPmzP835ryJR2kFBb")

    def test_leading_zero_maps_to_first_char(self):
        # 2×前导零 -> "11"; 0xff=255=4*58+23 -> "5Q"（base-x 语义）
        self.assertEqual(basex_encode(b"\x00\x00\xff"), "11" + "5Q")

    def test_empty(self):
        self.assertEqual(basex_encode(b""), "")


@unittest.skipUnless(_HAS_CRYPTO, "需要 pycryptodome（acode 依赖 DES）")
class TestAcodeGoldenVectors(unittest.TestCase):
    """五组端到端向量：(body, ts, token) -> A-code（页面运行时原值）。"""
    VECTORS = [
        ('{"a":1,"b":2}', 1700000000, "wss:testtok123",
         "i7vn3heAP6YfPWMKYQfRDKyxmECwn8SNSWfovlc/pE1NltSJCNQPvz6OWBigB/rI"),
        ('{"sender":"","file_size":1245406,"recvs":["social","public"]}', 1797738244,
         "wss:abc",
         "5/yAGu5kAppyL9vij1YT1GZOGx0t3EliTTon/oCqpFOn10lEsBqM0LrKQk+SQjGU"),
        ('{"x":"中文unicode"}', 1797739999, "wss:zz9",
         "mS61s0wc7AD+MauYTPqmuwoQJ9eSuGK5Tksau4GVyQ5+q0LGk6Mc/lrKcy1IZfDF"),
        ('{"n":123.456,"m":-7,"t":true,"z":null}', 1700001234, "tok-raw",
         "XHWw8RVfhj2mITUNqW+VabZFir26L+fnyPODp4H3FSNOke8d9N1H/UyKjlFfp0zL"),
        ('{"a":1}', 1700000001, "",
         "C+NC9llAmrw5eIVFNjAhKiZoU1i4y7jhyiIRAnz9WtHCLpgqZzEJKdKscA+pe7nB"),
    ]

    def test_vectors(self):
        for body, ts, tok, expected in self.VECTORS:
            with self.subTest(ts=ts, tok=tok[:8]):
                self.assertEqual(acode(body, ts, tok), expected)


@unittest.skipUnless(_HAS_CRYPTO, "需要 pycryptodome（DES 层）")
class TestDesLayer(unittest.TestCase):
    def test_des_cbc_vector(self):
        # gp.c("hello world","00000000") 的实测值
        import base64
        from Crypto.Cipher import DES
        key = b"00000000"
        pt = b"hello world" + bytes([5]) * 5
        ct = DES.new(key, DES.MODE_CBC, key).encrypt(pt)
        self.assertEqual(base64.b64encode(ct).decode(), "ZOgk5Vnjn10M4fjcwUQWow==")


if __name__ == "__main__":
    unittest.main()
