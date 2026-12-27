"""HTTP 客户端：会话、超时、重试、错误处理。"""
from __future__ import annotations

import json as _json
import logging
import random
import time

from curl_cffi import requests as cr

from . import protocol as P
from .errors import WssApiError, WssNetworkError, WssProtocolError
from .sign import sign_headers

log = logging.getLogger("wss")

DEFAULT_HEADERS = {
    "Prod": P.PROD,
    "X-TOKEN": "",
    "Origin": P.SITE,
    "Referer": P.SITE + "/",
    "Accept-Language": "en-US, en;q=0.9",
}


def _mask(token: str | None) -> str:
    return (token[:8] + "***") if token else "-"


class WssClient:
    """文叔叔 API 客户端。

    - 每个请求都有 connect/read 超时
    - 网络异常与 5xx 指数退避重试（带抖动）
    - code != 0 抛 WssApiError；addsend 的负数错误码抛 WssProtocolError（签名/风控诊断）
    - 上传分片 PUT 走独立的裸会话（避免把 X-TOKEN 泄漏给 COS 域）
    """

    def __init__(self, *, timeout=(10, 60), max_retries: int = 3,
                 backoff: float = 0.5, impersonate: str | None = "chrome"):
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.session = cr.Session(impersonate=impersonate)
        self.session.headers.update(DEFAULT_HEADERS)
        self.token: str | None = None
        self._put_session = cr.Session(impersonate=impersonate)  # 分片 PUT 和下载直链用，不带站点凭据

    # ---------- 基础请求 ----------
    def _send(self, path: str, payload: str | None, hdrs: dict) -> object:
        """发一个 POST 并返回响应对象（已含网络层重试）。"""
        url = P.API_BASE + path
        last_exc: Exception | None = None
        resp = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.post(url, data=payload, headers=hdrs, timeout=self.timeout)
            except Exception as e:  # curl_cffi RequestsError / 超时等
                last_exc = e
                resp = None
            if resp is not None and resp.status_code < 500:
                break
            if attempt < self.max_retries:
                delay = self.backoff * (2 ** attempt) + random.uniform(0, 0.2)
                log.debug("retry %d/%d POST %s in %.1fs", attempt + 1, self.max_retries,
                          path, delay)
                time.sleep(delay)
        if resp is None:
            raise WssNetworkError(f"POST {path} 网络失败(重试{self.max_retries}次): {last_exc}",
                                  hint="检查出网/DNS；沙箱环境需可访问 wenshushu.cn")
        if resp.status_code >= 500:
            raise WssNetworkError(f"POST {path} 服务端 {resp.status_code}（重试耗尽）")
        if resp.status_code == 429:
            raise WssNetworkError(
                f"POST {path} 被限流 HTTP 429",
                hint="服务端 /ap/* 限流（密集请求触发）：复用同一匿名 token、退避 30-60s 后重试；"
                     "不要每次调用都重新 login/anonymous")
        return resp

    @staticmethod
    def _parse_json(resp, path: str) -> dict:
        try:
            return resp.json()
        except Exception:
            raise WssApiError(-1, f"非 JSON 响应 (HTTP {resp.status_code}): {resp.text[:120]}", path)

    def post_raw(self, path: str, json_body=None, raw_body: str | None = None,
                 headers: dict | None = None) -> dict:
        """POST 并返回完整响应体 {code, message, data}。

        网络层（超时/5xx）会重试；业务 code 原样返回，由调用方判断。
        """
        payload = raw_body if raw_body is not None else (
            _json.dumps(json_body, separators=(",", ":")) if json_body is not None else None)
        hdrs = {"Content-Type": "application/json;charset=utf-8"} if payload is not None else {}
        if headers:
            hdrs.update(headers)
        return self._parse_json(self._send(path, payload, hdrs), path)

    def request(self, method: str, path: str, *, json_body=None, raw_body: str | None = None,
                headers: dict | None = None) -> dict:
        payload = raw_body if raw_body is not None else (
            _json.dumps(json_body, separators=(",", ":")) if json_body is not None else None)
        hdrs = {"Content-Type": "application/json;charset=utf-8"} if payload is not None else {}
        if headers:
            hdrs.update(headers)

        data = self._parse_json(self._send(path, payload, hdrs), path)
        code = data.get("code")
        if code != 0:
            msg = str(data.get("message") or "")
            if path == P.EP_ADDSEND and isinstance(code, int) and code < 0:
                raise WssProtocolError(
                    code, msg, path,
                    hint=f"user-agent error:{code}：A-code 签名被拒。服务端签名算法可能改了，"
                         "或者触发了风控(TCaptcha)。需要重新 hook 页面核对 verify.js。")
            raise WssApiError(code, msg, path)
        return data.get("data")

    def post(self, path: str, json_body=None, raw_body: str | None = None,
             headers: dict | None = None) -> dict:
        return self.request("POST", path, json_body=json_body, raw_body=raw_body, headers=headers)

    def put_bytes(self, url: str, chunk: bytes) -> None:
        """PUT 分片到 COS 预签名 URL（独立会话，不带站点凭据头）。"""
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                r = self._put_session.put(url, data=chunk, headers={"Content-Type": ""},
                                          timeout=(10, 300))
                if r.status_code in (200, 201, 204):
                    return
                last_exc = WssApiError(r.status_code, r.text[:200], "COS PUT")
            except WssApiError as e:
                last_exc = e
                if e.code in (403, 401):  # 预签名过期/不符 → 不重试，让上层换新 psurl
                    break
            except Exception as e:
                last_exc = e
            if attempt < self.max_retries:
                time.sleep(self.backoff * (2 ** attempt) + random.uniform(0, 0.2))
        raise WssNetworkError(f"分片 PUT 失败: {last_exc}")

    def get_stream(self, url: str, *, range_start: int | None = None,
                   chunk_size: int = 256 * 1024, timeout=(10, 300)):
        """流式 GET 直链（下载用，独立会话，不带 X-TOKEN）。

        返回 curl_cffi 响应对象，调用方负责检查 status_code（206 表示 Range 命中，403 表示签名过期）。
        """
        hdrs = {}
        if range_start is not None:
            hdrs["Range"] = f"bytes={range_start}-"
        return self._put_session.get(url, headers=hdrs, stream=True, timeout=timeout)

    # ---------- 业务端点 ----------
    def login(self) -> str:
        data = self.post(P.EP_LOGIN, json_body={"dev_info": "{}"})
        self.token = data["token"]
        self.session.headers["X-TOKEN"] = self.token
        log.info("login ok token=%s", _mask(self.token))
        return self.token

    def login_if_needed(self) -> str:
        """已有 token 就复用，避免重复调用 /login/anonymous 触发限流。"""
        return self.token or self.login()

    def addsend(self, body: dict) -> dict:
        """创建发送任务（需要 A-code 签名头）。"""
        body_str = _json.dumps(body, separators=(",", ":"))
        headers = sign_headers(body_str, self.token)
        return self.post(P.EP_ADDSEND, raw_body=body_str, headers=headers)

    def close(self):
        for s in (self.session, self._put_session):
            try:
                s.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
