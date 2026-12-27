"""命令行入口。

子命令：
  wss-upload upload   FILE [FILE...]    上传文件并生成分享链接（默认子命令）
  wss-upload download LINK [LINK...]    解析分享链接并下载文件

stdout 只输出结果（--json 时为单个 JSON 对象），日志和进度走 stderr。
退出码：0 成功，2 用法/输入错误，3 网络，4 API/协议，5 超时，6 不支持。
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import List, Optional

from .errors import WssError

# 不带子命令时（历史用法 `wss-upload FILE`）自动按 upload 处理
_SUBCOMMANDS = ("upload", "download")


def _add_upload_parser(sub) -> None:
    p = sub.add_parser("upload", help="上传文件并产出分享链接（默认子命令）")
    p.add_argument("files", nargs="+", help="要上传的文件（可多个，逐个成链）")
    p.add_argument("--json", action="store_true", help="stdout 输出 JSON")
    p.add_argument("--no-verify", action="store_true", help="跳过 mgrtask file_count 终验（不建议）")
    p.add_argument("--poll-timeout", type=float, default=120.0,
                   help="等待服务端挂载的秒数上限（默认 120）")
    p.add_argument("--retries", type=int, default=3, help="网络重试次数（默认 3）")
    p.add_argument("--timeout", type=float, default=60.0, help="单请求读超时秒（默认 60）")
    p.add_argument("-q", "--quiet", action="store_true", help="不输出进度日志")


def _add_download_parser(sub) -> None:
    p = sub.add_parser("download", help="解析分享链接并下载文件")
    p.add_argument("links", nargs="+", help="分享链接 / 16 位 token / 11 位 tid / 5 位取件码")
    p.add_argument("-o", "--out-dir", default=".", help="输出目录（默认当前目录）")
    p.add_argument("--password", "-p", default="", help="提取密码（need_pwd=true 时必填）")
    p.add_argument("--file", action="append", dest="files", metavar="NAME",
                   help="仅下载指定文件名/相对路径（可重复）")
    p.add_argument("--zip", action="store_true", dest="zip_bundle",
                   help="多文件时在线打包成单个 zip 下载（/ufile/zip 链路）")
    p.add_argument("--resume", action="store_true", help="尝试 Range 断点续传（.wss.part）")
    p.add_argument("--no-overwrite", action="store_true", help="跳过已存在的目标文件")
    p.add_argument("--no-recursive", action="store_true", help="不递归子目录")
    p.add_argument("--poll-timeout", type=float, default=120.0,
                   help="等待在线打包的秒数上限（默认 120）")
    p.add_argument("--retries", type=int, default=3, help="网络重试次数（默认 3）")
    p.add_argument("--timeout", type=float, default=60.0, help="单请求读超时秒（默认 60）")
    p.add_argument("--json", action="store_true", help="stdout 输出 JSON")
    p.add_argument("-q", "--quiet", action="store_true", help="不输出进度日志")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wss-upload",
        description="文叔叔匿名上传/下载（上传产出 24h 国内直链；下载解析分享链接）")
    sub = p.add_subparsers(dest="command", metavar="{upload,download}")
    _add_upload_parser(sub)
    _add_download_parser(sub)
    return p


def _normalize_argv(argv: List[str]) -> List[str]:
    """无子命令的历史用法 `wss-upload FILE [--json]` → 补上 `upload`。"""
    if not argv:
        return ["upload", "--help"]
    if argv[0] in ("-h", "--help"):
        return argv
    if argv[0] in _SUBCOMMANDS:
        return argv
    return ["upload"] + argv


def _configure_logging(quiet: bool) -> None:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.WARNING if quiet else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s")


def _cmd_upload(args) -> int:
    from .client import WssClient
    from .upload import upload_file

    progress = None if (args.json or args.quiet) else (lambda m: print(m, file=sys.stderr))
    results, errors = [], []
    exit_code = 0
    client = WssClient(timeout=(10, args.timeout), max_retries=args.retries)
    try:
        for path in args.files:
            try:
                res = upload_file(path, client=client, verify=not args.no_verify,
                                  poll_timeout=args.poll_timeout, progress=progress)
                results.append(res.to_dict())
                if not args.json:
                    print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
            except WssError as e:
                errors.append({"file": path, "error": e.to_dict()})
                exit_code = max(exit_code, e.exit_code)
                if not args.json:
                    print(f"[FAIL] {path}: {e}", file=sys.stderr)
            except Exception as e:  # 未预期的异常也写进 errors
                errors.append({"file": path,
                               "error": {"type": type(e).__name__, "message": str(e)}})
                exit_code = max(exit_code, 1)
                if not args.json:
                    print(f"[FAIL] {path}: {e!r}", file=sys.stderr)
    finally:
        client.close()

    if args.json:
        print(json.dumps({"ok": not errors, "results": results, "errors": errors},
                         ensure_ascii=False))
    return 0 if not errors else exit_code


def _cmd_download(args) -> int:
    from .client import WssClient
    from .download import download_share

    progress = None if (args.json or args.quiet) else (lambda m: print(m, file=sys.stderr))
    results, errors = [], []
    exit_code = 0
    client = WssClient(timeout=(10, args.timeout), max_retries=args.retries)
    try:
        for link in args.links:
            try:
                res_list = download_share(
                    link, args.out_dir, client=client, password=args.password,
                    files=args.files, zip_bundle=args.zip_bundle, resume=args.resume,
                    overwrite=not args.no_overwrite, recursive=not args.no_recursive,
                    poll_timeout=args.poll_timeout, progress=progress)
                for res in res_list:
                    results.append(res.to_dict())
                    if not args.json:
                        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
            except WssError as e:
                errors.append({"link": link, "error": e.to_dict()})
                exit_code = max(exit_code, e.exit_code)
                if not args.json:
                    print(f"[FAIL] {link}: {e}", file=sys.stderr)
            except Exception as e:
                errors.append({"link": link,
                               "error": {"type": type(e).__name__, "message": str(e)}})
                exit_code = max(exit_code, 1)
                if not args.json:
                    print(f"[FAIL] {link}: {e!r}", file=sys.stderr)
    finally:
        client.close()

    if args.json:
        print(json.dumps({"ok": not errors, "results": results, "errors": errors},
                         ensure_ascii=False))
    return 0 if not errors else exit_code


def main(argv: Optional[List[str]] = None) -> int:
    argv = _normalize_argv(list(sys.argv[1:] if argv is None else argv))
    args = build_parser().parse_args(argv)
    _configure_logging(getattr(args, "quiet", False))
    if args.command == "download":
        return _cmd_download(args)
    return _cmd_upload(args)


def download_main(argv: Optional[List[str]] = None) -> int:
    """`wss-download` console script 入口：等价于 `wss-upload download ...`。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help"):
        build_parser().parse_args(["download", "--help"])
        return 0
    return main(["download"] + args)


if __name__ == "__main__":
    sys.exit(main())
