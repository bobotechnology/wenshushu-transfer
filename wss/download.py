"""下载编排 — 分享链接解析 → 列文件 → 签名直链 → 流式落盘。

链路（逆向自 SPA + 实机验证 2026-12）:
    /t/<social_token> --/task/token--> tid
    /f/<tid> 或 c.wss.ink/f/<tid> --> tid 直接可用（短链是 302 到 /f/<tid>）
    5 位取件码 --/task/use_code--> tid
    tid --/task/mgrtask--> boxid, ufileid(根目录), need_pwd, notDownload, file_count
    boxid+ufileid --/ufile/nlist--> fileList[fid, fname, size, type(1文件/2目录)]
    fid --/dl/sign {ufileid, type:1}--> data.url (down.wss.show, exp=240s) --> GET 直下

多文件/在线打包 zip（可选，zip=True）:
    /ufile/zip {ids,bid,pid:"",task_type:"compress_download",compress_level:-1} -> processId
    轮询 /ufile/get_zip_unzip_process {uid:"",processIds:[processId]} 至 err_code==3
    /dl/sign {ufileid:processId, type:2} -> data.url (archive.wenshushu.cn)
"""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, asdict
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from . import protocol as P
from .client import WssClient
from .errors import (
    WssApiError, WssNetworkError, WssProtocolError, WssTimeoutError, WssUsageError,
)

log = logging.getLogger("wss")

# 分享链接域名（含镜像），这里只做基本校验
_SHARE_HOSTS = (
    "wenshushu.cn", "wenshushu.com", "wss1.cn", "wss.cc", "wss.ink", "wss.show",
    "wss.pet", "wss.email", "wss.zone", "ws28.cn", "ws59.cn", "wenxiaozhan.cn",
    "wenxiaozhan.com", "wenxiaozhan.net",
)

# 业务错误码到中文说明（来自 SPA 和实测）
_ERR_HINTS = {
    1003: "参数错误（缺字段 / 未知字段）",
    1004: "缺少 X-TOKEN 或 token 无效；/task/token 只接受裸分享 token（不接受 tid 或完整 URL）",
    1005: "X-TOKEN 无效或已过期，重新匿名登录",
    1009: "任务被举报封禁",
    1013: "任务已过期销毁（或 type=2 用在普通文件上）",
    1021: "操作太快，稍等后重试",
    1033: "匿名下载次数超限，需要登录账号",
    1060: "分享流量不足（需购买流量）",
    1066: "对方设置的下载/预览次数已用完",
    1083: "钥匙串不正确：普通任务调 /dl/sign 不能带 kid",
    1085: "文件不存在（ufileid 错误；或对 zip processId 用了 type=1）",
    1086: "文件夹不存在（bid 非法）",
    1088: "任务不存在（tid 错误；不要把 social/mgr token 当 tid）",
    1501: "业务繁忙（对目录 ID 调 /dl/sign 会这样）",
}


@dataclass
class DownloadResult:
    name: str
    path: str
    size: int
    fid: str = ""
    url: str = ""              # 签名直链（短时有效，仅供记录/调试）
    md5: str = ""              # CDN etag（若提供）
    skipped: bool = False      # True 时表示目标已存在且未覆盖

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TaskInfo:
    tid: str
    boxid: str
    ufileid: str               # 任务根目录 ID（不是文件 fid）
    task_type: str = ""
    role_type: str = ""
    need_pwd: bool = False
    not_download: bool = False
    file_count: int = 0
    file_size: int = 0
    expire: str = ""
    social_url: str = ""
    public_url: str = ""
    raw: Dict[str, Any] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("raw", None)
        return d


def _api_err(e: WssApiError, path: str) -> WssApiError:
    """给 WssApiError 补上按错误码查到的中文 hint。"""
    hint = _ERR_HINTS.get(e.code)
    if hint and not e.hint:
        return WssApiError(e.code, e.message, e.endpoint or path, hint=hint)
    return e


def parse_share_link(link: str) -> Tuple[str, str]:
    """解析分享链接，返回 (kind, value)。

    kind ∈ {"token", "tid", "code"}:
      - https://www.wenshushu.cn/t/<social_token>  → ("token", social_token)
      - https://www.wenshushu.cn/f/<tid>           → ("tid", tid)
      - https://c.wss.ink/f/<tid>                  → ("tid", tid)
      - 纯 16 位 token / 纯 11 位 tid / 5 位取件码 → 自动判定
    """
    if not link or not isinstance(link, str):
        raise WssUsageError("分享链接为空")
    s = link.strip()
    if "://" not in s and "/" not in s:
        # 裸字符串：按长度/形态判定
        if re.fullmatch(r"\d{5}", s):
            return "code", s
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
            return "tid", s
        if re.fullmatch(r"[A-Za-z0-9_-]{16}", s):
            return "token", s
        raise WssUsageError(f"无法识别的分享标识: {s!r}（需为链接、16 位 token、11 位 tid 或 5 位取件码）")

    if "://" not in s:
        s = "https://www.wenshushu.cn" + (s if s.startswith("/") else "/" + s)
    parsed = urlparse(s)
    host = (parsed.hostname or "").lower()
    if host and not any(host == h or host.endswith("." + h) for h in _SHARE_HOSTS):
        # 不阻断（可能有新镜像域名），只记录
        log.debug("非白名单域名: %s", host)
    seg = [p for p in parsed.path.split("/") if p]
    if not seg:
        raise WssUsageError(f"无法从链接解析路径: {link!r}")
    last = seg[-1]
    first = seg[0].lower()
    if first == "t":
        return "token", last
    if first in ("f", "s"):
        return "tid", last
    if first == "k":
        raise WssUsageError("暂不支持钥匙串链接 /k/<kid>（需 kid 参数）")
    # 其它情况按路径最后一段再解析一次
    return parse_share_link(last)


def resolve_tid(client: WssClient, link: str) -> Tuple[str, Dict[str, Any]]:
    """把分享链接/取件码解析成 (tid, task_token_data)。"""
    kind, value = parse_share_link(link)
    if kind == "tid":
        return value, {}
    if kind == "code":
        try:
            data = client.post(P.EP_USE_CODE, json_body={"code": value}) or {}
        except WssApiError as e:
            raise _api_err(e, P.EP_USE_CODE)
        tid = data.get("tid") or ""
        if not tid:
            raise WssProtocolError(-1, f"取件码 {value} 未返回 tid: {data}", P.EP_USE_CODE)
        return tid, data
    # kind == "token"
    try:
        data = client.post(P.EP_TASK_TOKEN, json_body={"token": value}) or {}
    except WssApiError as e:
        raise _api_err(e, P.EP_TASK_TOKEN)
    tid = data.get("tid") or ""
    if not tid:
        raise WssProtocolError(-1, f"分享 token {value} 未返回 tid: {data}", P.EP_TASK_TOKEN)
    return tid, data


def get_task(client: WssClient, tid: str, password: str = "") -> TaskInfo:
    """POST /task/mgrtask 取任务元信息。"""
    try:
        d = client.post(P.EP_MGRTASK, json_body={"tid": tid, "password": password, "ufileid": ""}) or {}
    except WssApiError as e:
        raise _api_err(e, P.EP_MGRTASK)
    need_pwd = bool(d.get("need_pwd"))
    if need_pwd and not password:
        raise WssUsageError(
            f"任务 {tid} 需要提取密码（need_pwd=true），请用 --password 传入",
            hint="再次调用 POST /ap/task/mgrtask 时带 password 字段",
        )
    return TaskInfo(
        tid=str(d.get("taskid") or tid),
        boxid=str(d.get("boxid") or ""),
        ufileid=str(d.get("ufileid") or ""),
        task_type=str(d.get("task_type") or ""),
        role_type=str(d.get("role_type") or ""),
        need_pwd=need_pwd,
        not_download=bool(d.get("notDownload")),
        file_count=int(str(d.get("file_count") or 0) or 0),
        file_size=int(str(d.get("file_size") or 0) or 0),
        expire=str(d.get("expire") or ""),
        social_url=str(d.get("social_url") or ""),
        public_url=str(d.get("public_url") or ""),
        raw=d,
    )


def _safe_name(name: str) -> str:
    """清洗文件名：去路径分隔符/控制字符，防止目录穿越。"""
    name = str(name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "_", name).strip()
    if name in ("", ".", ".."):
        return "_"
    return name


def list_files(client: WssClient, task: TaskInfo, *, recursive: bool = True,
               page_size: int = 50) -> List[Dict[str, Any]]:
    """递归列出任务下所有文件（type=1）；目录（type=2）下钻。

    返回条目附加 "_relpath" 字段（相对任务根目录，含子目录前缀）。
    """
    out: List[Dict[str, Any]] = []

    def walk(pid: str, prefix: str) -> None:
        start = 0
        while True:
            try:
                d = client.post(P.EP_NLIST, json_body={
                    "start": start, "sort": {"name": "asc"},
                    "bid": task.boxid, "pid": pid,
                    "options": {"uploader": "true"}, "size": page_size,
                }) or {}
            except WssApiError as e:
                raise _api_err(e, P.EP_NLIST)
            batch = d.get("fileList") or []
            if not batch:
                break
            for item in batch:
                fname = str(item.get("fname") or "")
                rel = f"{prefix}{fname}"
                if str(item.get("type")) == "2":  # 目录
                    if recursive:
                        walk(str(item.get("fid")), rel + "/")
                else:
                    item["_relpath"] = rel
                    out.append(item)
            if len(batch) < page_size:
                break
            start += len(batch)

    walk(task.ufileid, "")
    return out


def sign_download(client: WssClient, ufileid: str, *, is_zip: bool = False) -> Dict[str, Any]:
    """POST /dl/sign 取签名直链。请求体只能有 {ufileid, type} 两个键。"""
    body = {"ufileid": ufileid, "type": 2 if is_zip else 1}
    try:
        d = client.post(P.EP_DL_SIGN, json_body=body) or {}
    except WssApiError as e:
        raise _api_err(e, P.EP_DL_SIGN)
    if not d.get("url"):
        # 无 url：流量不足 / 需付费 / 风控
        detail = {k: d.get(k) for k in ("ttCount", "ttNeed", "pdCount", "isRisk", "spoiToken",
                                        "useWayCode", "ticket") if k in d}
        raise WssProtocolError(
            -2, f"/dl/sign 未返回 url（可能流量不足/需登录/风控）: {detail}", P.EP_DL_SIGN,
            hint="ttNeed!=0 表示分享流量不足；1033 表示匿名下载次数超限需登录；isRisk=1 为风控提示",
        )
    return d


def _download_one(client: WssClient, url: str, dest: str, *, size: Optional[int] = None,
                  resume: bool = False, progress: Optional[Callable[[int, int], None]] = None,
                  chunk_size: int = 256 * 1024) -> Tuple[int, str]:
    """流式下载直链到 dest。返回 (bytes_written, md5_from_etag)。

    支持 Range 续传（.wss.part 临时文件）；403（签名过期）抛 WssProtocolError 由上层重签。
    """
    part = dest + ".wss.part"
    have = 0
    if resume and os.path.exists(part):
        have = os.path.getsize(part)
        if size and have > size:
            have = 0
            os.remove(part)
    if not resume and os.path.exists(part):
        os.remove(part)

    md5 = ""
    resp = client.get_stream(url, range_start=have if have > 0 else None, chunk_size=chunk_size)
    try:
        status = resp.status_code
        if status == 403:
            raise WssProtocolError(403, "CDN 直链已过期或被篡改（HTTP 403）", "CDN GET",
                                   hint="cdn_sign 有效期约 240s，重新 /dl/sign 取新链接")
        if have > 0 and status == 200:
            # 服务端不支持 Range，从头写
            have = 0
            mode = "wb"
        elif have > 0 and status == 206:
            mode = "ab"
        elif status in (200, 206):
            mode = "wb"
        else:
            raise WssNetworkError(f"CDN GET 失败: HTTP {status} {resp.text[:120]}")
        etag = (resp.headers.get("etag") or "").strip('"')
        if re.fullmatch(r"[0-9a-fA-F]{32}", etag):
            md5 = etag.lower()
        total = size or int(resp.headers.get("content-length") or 0) + have
        written = have
        with open(part, mode) as f:
            for chunk in resp.iter_content(chunk_size=chunk_size):
                if not chunk:
                    continue
                f.write(chunk)
                written += len(chunk)
                if progress:
                    progress(written, total)
    finally:
        try:
            resp.close()
        except Exception:
            pass

    os.replace(part, dest)
    return written, md5


def zip_task(client: WssClient, task: TaskInfo, fids: List[str], *,
             poll_timeout: float = 120.0, interval: float = 1.0,
             progress: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """在线打包 → 轮询 → /dl/sign(type=2) → 返回签名数据（data 含 url/name/size）。"""
    try:
        d = client.post(P.EP_UFILE_ZIP, json_body={
            "ids": fids, "bid": task.boxid, "pid": "", "name": "",
            "task_type": "compress_download", "compress_level": -1,
        }) or {}
    except WssApiError as e:
        raise _api_err(e, P.EP_UFILE_ZIP)
    process_id = str(d.get("processId") or "")
    if not process_id:
        raise WssProtocolError(-1, f"/ufile/zip 未返回 processId: {d}", P.EP_UFILE_ZIP)

    end = time.monotonic() + poll_timeout
    name, length = "", 0
    while time.monotonic() < end:
        try:
            r = client.post(P.EP_ZIP_PROCESS, json_body={"uid": "", "processIds": [process_id]}) or {}
        except WssApiError as e:
            raise _api_err(e, P.EP_ZIP_PROCESS)
        lst = r.get("list") or []
        if lst:
            item = lst[0]
            err_code = item.get("err_code")
            name = str(item.get("name") or name)
            try:
                length = int(str(item.get("length") or length) or 0)
            except ValueError:
                pass
            if err_code == 3:
                break
            if err_code not in (0, 2):
                raise WssProtocolError(
                    err_code if isinstance(err_code, int) else -1,
                    f"在线打包失败: {item.get('rst') or item}", P.EP_ZIP_PROCESS)
            if progress:
                progress(f"打包中 pro={item.get('pro')} ({name or process_id})")
        time.sleep(interval)
    else:
        raise WssTimeoutError(
            f"等待在线打包超时（{poll_timeout:.0f}s, processId={process_id}）",
            hint="加大 --poll-timeout 重试")

    signed = sign_download(client, process_id, is_zip=True)
    signed.setdefault("name", name)
    if length and not signed.get("size"):
        signed["size"] = length
    signed["_process_id"] = process_id
    return signed


def download_share(link: str, out_dir: str = ".", *, client: Optional[WssClient] = None,
                   password: str = "", files: Optional[List[str]] = None,
                   zip_bundle: bool = False, resume: bool = False, overwrite: bool = True,
                   recursive: bool = True, poll_timeout: float = 120.0,
                   progress: Optional[Callable[[str], None]] = None) -> List[DownloadResult]:
    """下载一个文叔叔分享链接。

    Args:
        link: 分享链接（/t/<token>、/f/<tid>、c.wss.ink/f/<tid>）或裸 token/tid/取件码。
        out_dir: 输出目录（自动创建）。
        client: 复用 WssClient（缺省新建并在结束时关闭）。
        password: 提取密码（need_pwd=true 时必填）。
        files: 仅下载指定文件名/相对路径的条目（None = 全部）。
        zip_bundle: True 时把选中文件在线打包成单个 zip 下载（走 /ufile/zip 链路）。
        resume: True 时尝试 Range 断点续传（.wss.part）。
        overwrite: False 时跳过已存在的目标文件。
        recursive: 是否递归子目录（默认 True）。
        poll_timeout: 在线打包等待上限（秒）。
        progress: 可选回调 progress(msg: str)。
    """
    own = client is None
    cli = client or WssClient()
    try:
        cli.login_if_needed()
        tid, _tok = resolve_tid(cli, link)
        if progress:
            progress(f"解析成功 tid={tid}")
        task = get_task(cli, tid, password=password)
        if task.not_download:
            raise WssProtocolError(-3, f"任务 {tid} 禁止下载（notDownload=true）", P.EP_MGRTASK,
                                   hint="发送方关闭了下载权限")
        if progress:
            progress(f"任务 {tid}: {task.file_count} 个文件, {task.file_size}B, 剩余 {task.expire}s")

        entries = list_files(cli, task, recursive=recursive)
        if files:
            wanted = set(files)
            entries = [e for e in entries
                       if e.get("_relpath") in wanted or e.get("fname") in wanted]
        if not entries:
            raise WssProtocolError(-4, f"任务 {tid} 下没有可下载的文件", P.EP_NLIST)

        os.makedirs(out_dir, exist_ok=True)
        results: List[DownloadResult] = []

        if zip_bundle and len(entries) > 1:
            signed = zip_task(cli, task, [str(e["fid"]) for e in entries],
                              poll_timeout=poll_timeout, progress=progress)
            zname = _safe_name(signed.get("name") or f"{tid}.zip")
            if not zname.lower().endswith(".zip"):
                zname += ".zip"
            dest = os.path.join(out_dir, zname)
            if not overwrite and os.path.exists(dest):
                results.append(DownloadResult(name=zname, path=dest,
                                              size=os.path.getsize(dest),
                                              url=str(signed.get("url") or ""),
                                              skipped=True))
                return results
            n, md5 = _download_one(cli, signed["url"], dest,
                                   size=int(signed.get("size") or 0) or None,
                                   resume=resume,
                                   progress=(lambda w, t: progress(f"{zname}: {w}/{t}")) if progress else None)
            results.append(DownloadResult(name=zname, path=dest, size=n,
                                          url=str(signed.get("url") or ""), md5=md5))
            return results

        for e in entries:
            rel = str(e.get("_relpath") or e.get("fname") or e.get("fid"))
            safe_rel = "/".join(_safe_name(p) for p in rel.split("/"))
            dest = os.path.join(out_dir, safe_rel)
            size = int(str(e.get("size") or 0) or 0)
            if not overwrite and os.path.exists(dest) and (not size or os.path.getsize(dest) == size):
                results.append(DownloadResult(name=os.path.basename(dest), path=dest,
                                              size=os.path.getsize(dest), fid=str(e.get("fid")),
                                              skipped=True))
                continue
            os.makedirs(os.path.dirname(dest) or out_dir, exist_ok=True)
            signed = sign_download(cli, str(e["fid"]))
            url = str(signed["url"])
            if progress:
                progress(f"下载 {rel} ({size}B)")
            n, md5 = _download_one(
                cli, url, dest, size=size or None, resume=resume,
                progress=(lambda w, t, _r=rel: progress(f"{_r}: {w}/{t}")) if progress else None)
            results.append(DownloadResult(name=os.path.basename(dest), path=dest, size=n,
                                          fid=str(e.get("fid")), url=url, md5=md5))
        return results
    finally:
        if own:
            cli.close()
