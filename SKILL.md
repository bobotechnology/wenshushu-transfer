---
name: wenshushu-transfer
description: 文叔叔(wenshushu.cn)匿名上传/下载：上传本地文件返回中国内地免登录直链（24小时有效）；下载解析分享链接（/t/token、/f/tid、c.wss.ink 短链、5 位取件码）取回原文件。当需要把文件以可分享 URL 交付给中国大陆用户、或需要从文叔叔分享链接下载文件时使用。纯 Python，无浏览器依赖。
license: MIT
compatibility: Requires Python 3.9+; pure Python, no browser required; network access to wenshushu.cn and down.wss.show / archive.wenshushu.cn.
metadata:
  version: "1.1.0"
---

# 文叔叔匿名上传 / 下载

上传：把本地文件传到文叔叔匿名传送，拿到国内可以直接打开的链接。
下载：解析分享链接，取回原文件，支持多文件、递归目录和在线打包 zip。
不需要账号，不需要过验证码（2026-12 实测）。

## 使用

在仓库根目录执行：

```bash
./wss-upload <文件> [文件...] --json
./wss-download "<分享链接>" -o ./out --json
```

`./wss-upload download ...` 和 `./wss-download ...` 等价。

依赖会优先从 `vendor/` 加载（没有 pip 时先运行 `bash scripts/fetch_vendor.sh`），否则使用已安装的环境（`pip install -r requirements.txt` 或 `pip install .`）。

stdout 只输出一个 JSON，日志全部走 stderr。

上传输出：

```json
{"ok": true,
 "results": [{"name": "x.zip", "size": 1245406, "tid": "...", "fast": true,
              "public_url": "https://c.wss.ink/f/...",
              "social_url": "https://www.wenshushu.cn/t/...",
              "mgr_url": "...", "file_count": 1, "expires_hours": 24}],
 "errors": []}
```

下载输出：

```json
{"ok": true,
 "results": [{"name": "hosts", "path": "out/hosts", "size": 213,
              "fid": "fId00000001", "url": "https://down.wss.show/...",
              "md5": "a3f51a033f988bc3c16d343ac53bb25f", "skipped": false}],
 "errors": []}
```

给用户交付链接时用 `social_url`（wenshushu.cn 页面），`public_url`（c.wss.ink）是短链别名。

下载常用选项：`-p/--password` 提取密码，`--file NAME` 只下指定文件（可重复），`--zip` 多文件打包成单个 zip，`--resume` 断点续传，`--no-overwrite` 跳过已存在文件，`--no-recursive` 不递归子目录。

## 退出码

| 码 | 含义 | 处理方式 |
|---|---|---|
| 0 | 成功 | 解析 results 交付链接或文件 |
| 2 | 用法或输入错误（文件不存在、空文件、链接无法识别、需要密码） | 修正参数后重试 |
| 3 | 网络失败（重试耗尽） | 检查网络后重试 |
| 4 | API 或协议错误（签名被拒、空任务、任务过期/禁止下载/需要登录） | 看 error.hint，不要盲目重试 |
| 5 | 等待服务端挂载或在线打包超时 | 加大 `--poll-timeout` 重试一次 |
| 6 | 不支持（>1GB） | 拆分或压缩文件 |

## Python API

```python
from wss import upload_file, download_share, WssClient
with WssClient() as c:
    r1 = upload_file("a.pdf", client=c)     # 复用会话传多个文件
    r2 = upload_file("b.zip", client=c)
print(r1.social_url, r1.file_count)         # file_count >= 1 才算成功

with WssClient() as c:
    got = download_share("https://www.wenshushu.cn/t/<token>", "./out", client=c)
print(got[0].path, got[0].size, got[0].md5)
```

## 注意事项

- 链接 24 小时后过期，交付时提醒用户尽快保存
- 单文件最大 1GB，2MB 以内单片，超过 2MB 每片 2MB
- 上传成功以 `file_count >= 1` 为准，HTTP 200 和 copysend 成功都不够
- 下载直链 `down.wss.show` 240 秒过期，实现里每次下载前会重新调用 `/dl/sign`，不要缓存 url
- 匿名下载次数超限返回 `1033`，需要登录账号，本 skill 未实现登录态
- 同一秒内高频调用可能触发限流（`TR_A_OPERFAST` 或 HTTP 429），多文件之间间隔 1-2 秒，复用同一个匿名 token，不要反复登录
- 本项目逆向自网页接口，可能违反对方服务条款，仅限个人和研究用途

## 下载流程

```
/t/<social_token> --POST /ap/task/token {token}--> tid
/f/<tid> 或 c.wss.ink/f/<tid> --> tid（短链 302 到 /f/<tid>，tid 直接可用）
5 位取件码 --POST /ap/task/use_code {code}--> tid
tid --POST /ap/task/mgrtask {tid,password,ufileid:""}--> boxid, ufileid（根目录）
boxid+ufileid --POST /ap/ufile/nlist--> fileList[fid,fname,size,type]（type=2 是目录，递归下钻）
fid --POST /ap/dl/sign {ufileid,type:1}--> data.url --> GET 下载
多文件 --zip: /ufile/zip -> processId -> 轮询 /ufile/get_zip_unzip_process -> /dl/sign {ufileid:processId,type:2}
```

几个已知问题：`X-TOKEN` 只能发一个；`/dl/sign` 的 body 只能有 `{ufileid,type}`；普通任务带 `kid` 会返回 `1083`；旧端点 `/dl/zipsign`、`/dl/progress` 已 404。

## 故障排查

| 症状 | 原因 | 处理 |
|---|---|---|
| `user-agent error:-N` (WssProtocolError) | A-code 签名被服务端改版 | 按 [references/RE.md](references/RE.md) 重新比对 verify.js |
| `任务为空 file_count=0` | copysend 早于服务端异步挂载（轮询超时会直接抛退出码 5） | 加大 `--poll-timeout`；仍然失败说明时序变了 |
| COS PUT 403 | 预签名过期（大文件慢网） | 重试即可（每片会重新取 psurl） |
| 下载 `1033 TR_TP_MUST_LOGIN1` | 匿名下载次数超限 | 需要登录账号，本 skill 未实现 |
| 下载 `1013` | 任务已过期销毁 | 链接 24h 过期，无法恢复 |
| 下载 `1066` | 对方设置的下载或预览次数已用完 | 无法下载 |
| 下载 `1088` | 任务不存在（tid 错误，或把 token 当 tid） | 检查链接，用 `/t/` 链接走 task/token |
| 下载 `1085` | 文件不存在（ufileid 错误，或对 zip 用了 type=1） | 走 nlist 取 fid，zip 用 type=2 |
| 下载 `1083` | 钥匙串不正确（普通任务传了 kid） | `/dl/sign` 不要带 kid |
| 下载 `1501` | 业务繁忙（对目录 ID 调了 `/dl/sign`） | 用 nlist 里的文件 fid，不要用根 ufileid |
| CDN GET 403 | 签名直链过期（超过 240s）或被篡改 | 重新调用 `/dl/sign` 取新 url |
| 需要密码（WssUsageError need_pwd） | 分享设置了提取密码 | 用 `--password` 传入 |
| 验证码或 TCaptcha 相关错误 | 风控升级 | 换出口 IP 或降低频率；本 skill 未实现过验证码 |

## 测试

```bash
# 离线单测，不需要网络；没有 pip 时先加 PYTHONPATH=vendor:.
python -m unittest discover -s tests -v
# 网络测试（真实上传和上传下载往返）
RUN_WSS_NETWORK=1 python -m unittest tests.test_e2e_network -v
```

`tests/test_sign.py` 里的签名向量来自页面运行时 `window.gp.a` 的实测结果。服务端改版后离线测试仍然会通过，失败的是线上的 addsend（退出码 4 加 hint）。到时候按 [references/RE.md](references/RE.md) 重新比对并更新向量。
