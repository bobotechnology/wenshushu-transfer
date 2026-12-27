"""下载链路的离线测试：链接解析、错误码映射、文件名清洗。"""
import unittest

try:  # download 依赖 curl_cffi（client）；缺失时仅跳过
    from wss.download import parse_share_link, _safe_name, _api_err
    from wss.errors import WssUsageError, WssApiError
    _HAS_DL = True
except ImportError:  # pragma: no cover
    _HAS_DL = False


@unittest.skipUnless(_HAS_DL, "需要 curl_cffi（wss.download 依赖）")
class TestParseShareLink(unittest.TestCase):
    def test_social_token_url(self):
        self.assertEqual(
            parse_share_link("https://www.wenshushu.cn/t/AbCdEfGhIjKlMnOp"),
            ("token", "AbCdEfGhIjKlMnOp"))

    def test_short_link_tid(self):
        self.assertEqual(
            parse_share_link("https://c.wss.ink/f/tId00000001"), ("tid", "tId00000001"))

    def test_www_f_tid(self):
        self.assertEqual(
            parse_share_link("https://www.wenshushu.cn/f/tId00000001"), ("tid", "tId00000001"))

    def test_bare_token(self):
        self.assertEqual(parse_share_link("AbCdEfGhIjKlMnOp"), ("token", "AbCdEfGhIjKlMnOp"))

    def test_bare_tid(self):
        self.assertEqual(parse_share_link("tId00000001"), ("tid", "tId00000001"))

    def test_take_code(self):
        self.assertEqual(parse_share_link("12345"), ("code", "12345"))

    def test_mirror_domain(self):
        self.assertEqual(parse_share_link("https://wss.ink/f/tId00000001"), ("tid", "tId00000001"))

    def test_keychain_unsupported(self):
        with self.assertRaises(WssUsageError):
            parse_share_link("https://www.wenshushu.cn/k/abcdefghijk")

    def test_empty_rejected(self):
        with self.assertRaises(WssUsageError):
            parse_share_link("")

    def test_garbage_rejected(self):
        with self.assertRaises(WssUsageError):
            parse_share_link("not a link !!!")


@unittest.skipUnless(_HAS_DL, "需要 curl_cffi（wss.download 依赖）")
class TestSafeName(unittest.TestCase):
    def test_strips_path_traversal(self):
        self.assertEqual(_safe_name("../../etc/passwd"), "passwd")
        self.assertEqual(_safe_name("a/b/c.txt"), "c.txt")
        self.assertEqual(_safe_name("..\\..\\win.ini"), "win.ini")

    def test_empty_and_dots(self):
        self.assertEqual(_safe_name(""), "_")
        self.assertEqual(_safe_name(".."), "_")
        self.assertEqual(_safe_name("."), "_")

    def test_keeps_unicode(self):
        self.assertEqual(_safe_name("中文 文件(1).zip"), "中文 文件(1).zip")


@unittest.skipUnless(_HAS_DL, "需要 curl_cffi（wss.download 依赖）")
class TestErrorHints(unittest.TestCase):
    def test_known_code_gets_hint(self):
        e = _api_err(WssApiError(1033, "TR_TP_MUST_LOGIN1", "/dl/sign"), "/dl/sign")
        self.assertIsNotNone(e.hint)
        self.assertIn("登录", e.hint)

    def test_unknown_code_keeps_hint_none(self):
        e = _api_err(WssApiError(99999, "?", "/x"), "/x")
        self.assertIsNone(e.hint)

    def test_existing_hint_preserved(self):
        orig = WssApiError(1085, "TR_TIPS172", "/dl/sign", hint="custom")
        self.assertEqual(_api_err(orig, "/dl/sign").hint, "custom")


if __name__ == "__main__":
    unittest.main()
