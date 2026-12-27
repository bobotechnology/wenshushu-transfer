"""异常定义。所有对外异常都是 WssError 的子类。"""
from __future__ import annotations


class WssError(Exception):
    """基类。exit_code 供 CLI 映射进程退出码。"""
    exit_code = 1

    def __init__(self, message: str, *, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint

    def to_dict(self) -> dict:
        d = {"type": type(self).__name__, "message": self.message}
        if self.hint:
            d["hint"] = self.hint
        return d


class WssUsageError(WssError):
    """调用方错误（文件不存在、参数非法等）。"""
    exit_code = 2


class WssNetworkError(WssError):
    """网络层失败（重试用尽）。"""
    exit_code = 3


class WssApiError(WssError):
    """服务端返回 code != 0。"""
    exit_code = 4

    def __init__(self, code, message: str, endpoint: str = "", *, hint: str | None = None):
        super().__init__(f"[{endpoint or '?'}] code={code} message={message}", hint=hint)
        self.code = code
        self.endpoint = endpoint

    def to_dict(self) -> dict:
        d = super().to_dict()
        d.update({"code": self.code, "endpoint": self.endpoint})
        return d


class WssProtocolError(WssApiError):
    """协议级错误：签名被拒、任务为空等，通常是服务端改版。"""
    exit_code = 4


class WssTimeoutError(WssError):
    """等待服务端异步过程超时。"""
    exit_code = 5


class WssNotSupportedError(WssError):
    """超出已知协议能力（如匿名上传超过 1GB）。"""
    exit_code = 6
