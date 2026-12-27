"""上传流程：流式哈希、分片、秒传，上传完成后校验任务。"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass, asdict, field
from typing import Callable, Optional, Tuple

from . import protocol as P
from .client import WssClient
from .errors import WssApiError, WssProtocolError, WssTimeoutError, WssUsageError

log = logging.getLogger("wss")


@dataclass
class UploadResult:
    name: str
    size: int
    tid: str
    fast: bool                      # 是否命中秒传
    public_url: str                 # 国内直链（无需登录）
    social_url: str                 # wenshushu.cn 落地页
    mgr_url: str
    social_token: str = ""
    file_count: int = 0             # mgrtask 复核值，必须 ≥1
    expires_hours: int = P.LINK_TTL_HOURS

    def to_dict(self) -> dict:
        return asdict(self)


def stream_hashes(path: str, block: int = 1 << 20) -> Tuple[int, str, str]:
    """流式计算 (size, md5hex, sha1hex)。"""
    md5h, sha1h = hashlib.md5(), hashlib.sha1()
    size = 0
    with open(path, "rb") as f:
        while True:
            blk = f.read(block)
            if not blk:
                break
            md5h.update(blk)
            sha1h.update(blk)
            size += len(blk)
    return size, md5h.hexdigest(), sha1h.hexdigest()


def _wait_copy_done(client: WssClient, up_id: str, *, deadline_s: float,
                    interval: float = 1.0, progress: Optional[Callable[[str], None]] = None) -> bool:
    """轮询 /ufile/getprocess 等服务端把文件挂进任务箱。

    返回 True 表示服务端确认挂载完成（rst=success 或 pro ∈ {99,100}）。
    超时抛 WssTimeoutError（退出码 5），不再调用 copysend，否则会得到 file_count=0 的空任务。
    """
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            d = client.post(P.EP_GETPROCESS, json_body={"processId": up_id}) or {}
        except WssApiError as e:
            log.warning("getprocess code=%s msg=%s（继续等待）", e.code, e.message)
            time.sleep(interval)
            continue
        if d.get("err_code"):
            raise WssProtocolError(d["err_code"], f"服务端拷贝失败: {d}", P.EP_GETPROCESS)
        if d.get("rst") == "success" or str(d.get("pro")) in ("99", "100"):
            if progress:
                progress(f"服务端挂载完成 pro={d.get('pro')}")
            return True
        if progress:
            progress(f"等待服务端挂载 pro={d.get('pro')}")
        time.sleep(interval)
    raise WssTimeoutError(
        f"等待服务端挂载超时（{deadline_s:.0f}s, upId={up_id}）",
        hint="加大 --poll-timeout 重试一次；仍然超时说明 getprocess 的时序变了")


def upload_file(path: str, *, client: Optional[WssClient] = None, verify: bool = True,
                poll_timeout: float = 120.0,
                progress: Optional[Callable[[str], None]] = None) -> UploadResult:
    """上传单个文件并返回带链接的结果。

    Args:
        path: 本地文件路径。
        client: 复用已有 WssClient（缺省新建并在结束时关闭）。
        verify: 上传后调用 mgrtask 检查 file_count >= 1，建议保持开启。
        poll_timeout: 等待服务端异步挂载的秒数上限；超时抛 WssTimeoutError。
        progress: 进度回调 progress(msg: str)，不写 stdout。
    """
    if not os.path.isfile(path):
        raise WssUsageError(f"文件不存在: {path}")
    name = os.path.basename(path)
    size, md5, sha1 = stream_hashes(path)
    cm = hashlib.sha1(md5.encode()).hexdigest()   # 协议第三哈希: sha1(md5hex)
    part_size, ispart = P.plan_chunks(size)

    own = client is None
    cli = client or WssClient()
    try:
        cli.login_if_needed()
        task = cli.addsend(P.make_addsend_body(size))
        tid, bid, ufileid = task["tid"], task["bid"], task["ufileid"]
        if progress:
            progress(f"任务已创建 tid={tid} ({size}B, {'多片' if ispart else '单片'})")

        up = cli.post(P.EP_GETUPID, json_body={
            "preid": ufileid, "boxid": bid, "linkid": tid, "utype": "sendcopy",
            "originUpid": "", "length": size, "count": 1})
        up_id = up["upId"]

        fast_resp = cli.post(P.EP_FAST, json_body={
            "hash": {"cm1": md5, "cs1": sha1, "cm": cm},
            "uf": {"name": name, "boxid": bid, "preid": ufileid},
            "upId": up_id})
        fast = fast_resp.get("status") == 1

        if not fast:
            total_parts = (size + part_size - 1) // part_size
            with open(path, "rb") as f:
                for idx in range(1, total_parts + 1):
                    chunk = f.read(part_size)
                    ps = cli.post(P.EP_PSURL, json_body={
                        "ispart": ispart, "fname": name, "partnu": idx,
                        "fsize": len(chunk), "upId": up_id})
                    cli.put_bytes(ps["url"], chunk)
                    if progress:
                        progress(f"分片 {idx}/{total_parts} 上传完成 ({len(chunk)}B)")
            cli.post(P.EP_COMPLETE, json_body={
                "ispart": ispart, "fname": name,
                "location": {"boxid": bid, "preid": ufileid}, "upId": up_id})
        else:
            if progress:
                progress("秒传命中（服务端已有相同内容）")

        _wait_copy_done(cli, up_id, deadline_s=poll_timeout, progress=progress)

        links = cli.post(P.EP_COPYSEND, json_body={"tid": tid, "bid": bid, "ufileid": ufileid})

        file_count = 0
        if verify:
            mgr = cli.post(P.EP_MGRTASK, json_body={"tid": tid, "password": "", "ufileid": ""}) or {}
            file_count = int(mgr.get("file_count") or 0)
            if file_count < 1:
                raise WssProtocolError(
                    -100, f"任务为空 (file_count={file_count})", P.EP_MGRTASK,
                    hint="服务端异步挂载未完成或失败；增大 --poll-timeout 重试，"
                         "或者 getprocess/copysend 的时序变了")

        return UploadResult(
            name=name, size=size, tid=tid, fast=fast,
            public_url=links.get("public_url", ""), social_url=links.get("social_url", ""),
            mgr_url=links.get("mgr_url", ""), social_token=links.get("social_token", ""),
            file_count=file_count,
        )
    finally:
        if own:
            cli.close()
