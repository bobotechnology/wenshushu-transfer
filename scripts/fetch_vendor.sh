#!/usr/bin/env bash
# 无 pip 环境依赖获取：从 PyPI 拉取匹配当前 Python/平台/架构的 wheel 并解包到 vendor/
# 用法: bash scripts/fetch_vendor.sh
# 覆盖: macOS (arm64/x86_64) · Linux (x86_64/aarch64) · Windows (amd64/arm64)
# 注: Windows arm64 + Python 3.9 无 cffi 2.0.0 wheel（该平台请用 pip 或 Python 3.10+）。
# 版本分流与 pyproject.toml / requirements.txt 一致（见下方 PY_PINS 注释）。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$HERE/vendor"
mkdir -p "$OUT"
python3 - "$OUT" <<'PYEOF'
import json, os, platform, re, sys, urllib.request, zipfile

out = sys.argv[1]
ver = sys.version_info
cp = "cp%d%d" % ver[:2]
mach = platform.machine().lower()
arch = {"x86_64": "x86_64", "amd64": "x86_64",
        "aarch64": "aarch64", "arm64": "aarch64"}.get(mach, mach)

# ---- 版本锁定（PyPI requires_python 实测，2026-12）----
# curl_cffi: 0.14.0 起 requires_python >=3.10；0.13.0 是最后一个支持 3.9 的稳定版。
# cffi:      2.1.x 起 requires_python >=3.10；2.0.0 是最后一个支持 3.9 的版本。
# pycparser: 3.0+  requires_python >=3.10；2.23 是最后一个支持 3.9 的版本。
# (版本上限, 锁定版本)：当前 Python 低于上限时用锁定版本，否则取 PyPI 最新版。
PY_PINS = {
    "curl_cffi": ((3, 10), "0.13.0"),
    "cffi":      ((3, 10), "2.0.0"),
    "pycparser": ((3, 11), "2.23"),
}
# (包名, 是否纯 Python 包)。非纯 Python 包按 平台+架构+abi 选 wheel。
specs = [
    ("curl_cffi",    False),
    ("pycryptodome", False),
    ("cffi",         False),
    ("pycparser",    True),
    ("certifi",      True),
]


def py_tag_ok(fname: str) -> bool:
    """abi3 轮子按 cpXY 前缀向前兼容；非 abi3 必须匹配当前 cpXY。"""
    if "abi3" in fname:
        m = re.search(r"cp(\d)(\d+)-abi3", fname)
        return bool(m) and ver >= (int(m.group(1)), int(m.group(2)))
    return cp in fname or "py3-none-any" in fname


def plat_tag_ok(fname: str) -> bool:
    # fname 形如 pkg-ver-cp39-abi3-macosx_11_0_arm64.whl → 平台标签段在末尾
    tag = fname[:-4].split("-")[-1]
    if tag == "none-any":
        return True
    if sys.platform == "darwin":
        mtag = "arm64" if arch == "aarch64" else arch  # macOS 标签用 arm64 而非 aarch64
        return tag.startswith("macosx") and (mtag in tag or "universal2" in tag or "intel" in tag)
    if sys.platform.startswith("linux"):
        return (tag.startswith("manylinux") or tag.startswith("musllinux")) and arch in tag
    if sys.platform == "win32":
        return ((tag == "win_amd64" and arch == "x86_64")
                or (tag == "win_arm64" and arch == "aarch64"))
    return False


def pick_wheel(files, pure: bool):
    cands = [f for f in files if f["filename"].endswith(".whl")]
    if pure:
        cands = [f for f in cands if f["filename"].endswith("-none-any.whl")]
    else:
        cands = [f for f in cands if not f["filename"].endswith("-none-any.whl")
                 and py_tag_ok(f["filename"]) and plat_tag_ok(f["filename"])]
    return cands[0] if cands else None


for pkg, pure in specs:
    url = f"https://pypi.org/pypi/{pkg}/json"
    pin = PY_PINS.get(pkg)
    if pin and ver < pin[0]:
        url = f"https://pypi.org/pypi/{pkg}/{pin[1]}/json"
    with urllib.request.urlopen(url, timeout=30) as r:
        d = json.load(r)

    wheel = pick_wheel(d["urls"], pure)
    if wheel is None:
        sys.exit(f"[fetch_vendor] 找不到 {pkg} {d['info']['version']} 适配 "
                 f"{sys.platform}/{arch}/{cp} 的 wheel；请改用 pip install -r requirements.txt")

    path = os.path.join(out, wheel["filename"])
    print("↓", wheel["filename"])
    urllib.request.urlretrieve(wheel["url"], path)
    zipfile.ZipFile(path).extractall(out)
    os.remove(path)

print("[fetch_vendor] done →", out)
print("使用: PYTHONPATH=vendor:. python3 -m wss.cli <file>   或直接 ./wss-upload <file>")
PYEOF
