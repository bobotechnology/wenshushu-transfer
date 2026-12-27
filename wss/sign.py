"""A-code 签名，纯函数，可以离线单测（测试向量见 tests/test_sign.py）。

算法还原自 verify.c428b0d6.js 混淆模块 "/7QA"：

    Req-Time : 秒级时间戳
    key      = dual_index(str(Req-Time)) + "000"        # 8 字节 DES 密钥, iv = key
    dual_index(s): 从末位往前取 5 个字符 c, 逐个追加 s[int(c)]   # JS: n[n[o]]
    digest   = md5hex(body_str + token)                  # token=None 时按 JS 语义拼 "undefined"
    b58      = base-x(utf8(digest), ALPHABET)            # 自定义 58 字符表(去 0OIl)
    A-code   = base64(DES-CBC-PKCS7(b58, key, iv=key))

注意:
  * body_str 键序敏感，必须和实际发送的字节一致；
  * 只有 POST /task/addsend 需要签名头，其它接口不需要。
"""
from __future__ import annotations

import base64
import hashlib
import time

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

__all__ = ["ALPHABET", "basex_encode", "derive_des_key", "acode", "sign_headers"]


def basex_encode(data: bytes, alphabet: str = ALPHABET) -> str:
    """base-x 大数进制转换编码（等价 npm base-x / bs58 语义，含前导零映射）。"""
    base = len(alphabet)
    n_zero = 0
    for b in data:
        if b == 0:
            n_zero += 1
        else:
            break
    rest = data[n_zero:]
    n = int.from_bytes(rest, "big") if rest else 0
    out = []
    while n > 0:
        n, r = divmod(n, base)
        out.append(alphabet[r])
    return alphabet[0] * n_zero + "".join(reversed(out))


def derive_des_key(req_time: int | str) -> bytes:
    """JS `_(ts)+"000"`: 双重索引取 5 字符。ts 必须为 ≥6 位数字串（秒级时间戳天然满足）。"""
    n = str(int(req_time))
    if len(n) < 6 or not n.isdigit():
        raise ValueError(f"req_time 需为至少 6 位数字时间戳: {req_time!r}")
    e = []
    o = len(n) - 1
    while o >= len(n) - 5:
        e.append(n[int(n[o])])  # JS: n[n[o]]，字符本身当索引
        o -= 1
    key = "".join(e) + "000"
    return key.encode("ascii")


def acode(body_str: str, req_time: int | str, token: str | None) -> str:
    """计算 A-code。body_str 必须是实际发送的 JSON 字符串。"""
    from Crypto.Cipher import DES  # 惰性导入，只有计算签名时才需要 pycryptodome

    if token is None:  # JS 里 undefined + string => "undefined"
        token = "undefined"
    digest = hashlib.md5((body_str + token).encode("utf-8")).hexdigest()
    plaintext = basex_encode(digest.encode("ascii")).encode("utf-8")
    key = derive_des_key(req_time)
    pad = 8 - len(plaintext) % 8  # PKCS7
    ct = DES.new(key, DES.MODE_CBC, key).encrypt(plaintext + bytes([pad]) * pad)
    return base64.b64encode(ct).decode("ascii")


def sign_headers(body_str: str, token: str | None, req_time: int | None = None) -> dict:
    """生成 addsend 需要的两个签名头。req_time 缺省取当前时间。"""
    ts = int(time.time()) if req_time is None else int(req_time)
    return {"Req-Time": str(ts), "A-code": acode(body_str, ts, token)}
