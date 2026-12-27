import unittest

from wss.protocol import plan_chunks, make_addsend_body, CHUNK_2MB, MAX_ANON_BYTES
from wss.errors import WssNotSupportedError, WssUsageError, WssTimeoutError

try:  # upload 依赖 curl_cffi；缺失时仅跳过与编排相关的测试
    from wss.upload import _wait_copy_done
    _HAS_CLIENT = True
except ImportError:  # pragma: no cover - 无 curl_cffi 的纯离线环境
    _HAS_CLIENT = False


class TestPlanChunks(unittest.TestCase):
    def test_small_single_part(self):
        self.assertEqual(plan_chunks(500_000), (500_000, False))

    def test_exact_2mb_single(self):
        self.assertEqual(plan_chunks(CHUNK_2MB), (CHUNK_2MB, False))

    def test_multi_part(self):
        self.assertEqual(plan_chunks(3_000_000), (CHUNK_2MB, True))

    def test_zero_rejected(self):
        with self.assertRaises(WssUsageError):
            plan_chunks(0)

    def test_over_1gb_rejected(self):
        with self.assertRaises(WssNotSupportedError):
            plan_chunks(MAX_ANON_BYTES + 1)


class TestAddsendBody(unittest.TestCase):
    def test_fields_complete(self):
        b = make_addsend_body(123)
        self.assertEqual(b["file_size"], 123)
        self.assertEqual(b["expire"], "1")
        self.assertEqual(b["recvs"], ["social", "public"])
        # 键序即签名字节序 — 固定断言防误改
        self.assertEqual(list(b.keys())[:4], ["sender", "remark", "isextension", "pwd"])


class _FakeClient:
    """getprocess 一直返回未完成，用来测试超时分支。"""

    def __init__(self):
        self.calls = 0

    def post(self, path, json_body=None, raw_body=None, headers=None):
        self.calls += 1
        return {"rst": "wait", "pro": 10}


@unittest.skipUnless(_HAS_CLIENT, "需要 curl_cffi（wss.upload 依赖）")
class TestWaitCopyDone(unittest.TestCase):
    def test_timeout_raises_exit5(self):
        fake = _FakeClient()
        with self.assertRaises(WssTimeoutError) as ctx:
            _wait_copy_done(fake, "up123", deadline_s=0.05, interval=0.01)
        self.assertEqual(ctx.exception.exit_code, 5)
        self.assertIn("up123", ctx.exception.message)
        self.assertGreaterEqual(fake.calls, 1)

    def test_success_returns_true(self):
        class _Done(_FakeClient):
            def post(self, path, json_body=None, raw_body=None, headers=None):
                self.calls += 1
                return {"rst": "success", "pro": 100}

        self.assertTrue(_wait_copy_done(_Done(), "up123", deadline_s=1.0, interval=0.01))


try:  # 仅校验幂等逻辑，不触网（client 依赖 curl_cffi）
    from wss.client import WssClient
    _HAS_WSS_CLIENT = True
except ImportError:  # pragma: no cover
    _HAS_WSS_CLIENT = False


@unittest.skipUnless(_HAS_WSS_CLIENT, "需要 curl_cffi（wss.client 依赖）")
class TestLoginReuse(unittest.TestCase):
    def test_login_if_needed_only_logs_in_once(self):
        c = WssClient()
        calls = []

        def fake_login():
            calls.append(1)
            c.token = "tok"
            return c.token

        c.login = fake_login  # type: ignore[method-assign]
        try:
            self.assertEqual(c.login_if_needed(), "tok")
            self.assertEqual(c.login_if_needed(), "tok")
            self.assertEqual(len(calls), 1)
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
