"""协议常量与分片规划。

分片规则（逆向自 app.js 的 chunk 函数 g(size)）：
  size ≤ 2MB          -> 整文件单片, ispart=False
  2MB < size ≤ 1GB    -> 每片 2MB,    ispart=True
  size > 1GB          -> 未支持（存在 6/10/14MB 档位但未实测; 匿名发送上限本身≈1GB）
"""
from __future__ import annotations

from .errors import WssNotSupportedError, WssUsageError

SITE = "https://www.wenshushu.cn"
API_BASE = SITE + "/ap"
PROD = "com.wenshushu.web.pc"

EP_LOGIN = "/login/anonymous"
EP_ADDSEND = "/task/addsend"
EP_GETUPID = "/uploadv2/getupid"
EP_FAST = "/uploadv2/fast"
EP_PSURL = "/uploadv2/psurl"
EP_COMPLETE = "/uploadv2/complete"
EP_GETPROCESS = "/ufile/getprocess"
EP_COPYSEND = "/task/copysend"
EP_MGRTASK = "/task/mgrtask"

# 下载链路（逆向自 SPA + 实机验证 2026-12）
EP_TASK_TOKEN = "/task/token"            # /t/<social_token> → tid
EP_USE_CODE = "/task/use_code"           # 5 位取件码 → tid
EP_NLIST = "/ufile/nlist"                # 列目录（支持文件夹递归）
EP_DL_SIGN = "/dl/sign"                  # 单文件/在线zip 签名直链
EP_UFILE_ZIP = "/ufile/zip"              # 在线打包
EP_ZIP_PROCESS = "/ufile/get_zip_unzip_process"  # 打包进度轮询

CHUNK_2MB = 2 * 1024 * 1024
MAX_ANON_BYTES = 1 * 1024 * 1024 * 1024
LINK_TTL_HOURS = 24  # addsend expire="1" → 1 天


def plan_chunks(size: int) -> tuple[int, bool]:
    """返回 (part_size, ispart)。单片时 part_size == size。"""
    if size <= 0:
        raise WssUsageError("空文件不可上传")
    if size > MAX_ANON_BYTES:
        raise WssNotSupportedError(
            f"文件 {size}B 超过匿名上传上限 1GB（更大分片档位未实测）",
            hint="压缩/拆分文件，或改用登录态/官方渠道",
        )
    if size <= CHUNK_2MB:
        return size, False
    return CHUNK_2MB, True


def make_addsend_body(size: int, file_count: int = 1) -> dict:
    """addsend 请求体模板。字段和顺序要和网页端一致，签名就是对这个字符串算的。"""
    return {
        "sender": "", "remark": "", "isextension": False, "pwd": "", "expire": "1",
        "recvs": ["social", "public"], "file_size": size, "file_count": file_count,
        "notSaveTo": False, "trafficStatus": 0, "task_traffic_limit": "",
        "downPreCountLimit": 0, "notDownload": False, "notPreview": False,
        "fileDisplay": 0,
    }
