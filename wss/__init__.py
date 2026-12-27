"""wss — 文叔叔(wenshushu.cn)匿名上传/下载 SDK

纯 Python 实现，不依赖浏览器。协议和 A-code 签名逆向自：
  - app.4491e4be.js / chunk_index.89c466a6.js（接口调用）
  - verify.c428b0d6.js 模块 "/7QA"（A-code 签名，已和页面运行时比对过）

curl_cffi 采用惰性导入，只计算签名或协议时不需要安装。
"""
from .errors import (
    WssError, WssUsageError, WssNetworkError, WssApiError,
    WssProtocolError, WssTimeoutError, WssNotSupportedError,
)
from .sign import acode, sign_headers, basex_encode, derive_des_key

__version__ = "1.1.0"

_LAZY = {
    "WssClient": (".client", "WssClient"),
    "upload_file": (".upload", "upload_file"),
    "UploadResult": (".upload", "UploadResult"),
    "download_share": (".download", "download_share"),
    "DownloadResult": (".download", "DownloadResult"),
    "TaskInfo": (".download", "TaskInfo"),
    "resolve_tid": (".download", "resolve_tid"),
    "get_task": (".download", "get_task"),
    "list_files": (".download", "list_files"),
    "sign_download": (".download", "sign_download"),
    "zip_task": (".download", "zip_task"),
}

__all__ = [
    "WssError", "WssUsageError", "WssNetworkError", "WssApiError",
    "WssProtocolError", "WssTimeoutError", "WssNotSupportedError",
    "acode", "sign_headers", "basex_encode", "derive_des_key",
    "WssClient", "upload_file", "UploadResult",
    "download_share", "DownloadResult", "TaskInfo",
    "resolve_tid", "get_task", "list_files", "sign_download", "zip_task",
    "__version__",
]


def __getattr__(name: str):
    """按需导入依赖 curl_cffi 的模块。"""
    if name in _LAZY:
        import importlib
        mod_name, attr = _LAZY[name]
        mod = importlib.import_module(mod_name, __name__)
        return getattr(mod, attr)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(list(globals().keys()) + list(_LAZY.keys()))
