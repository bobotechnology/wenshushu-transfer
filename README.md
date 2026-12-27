# wenshushu-transfer

文叔叔（[wenshushu.cn](https://www.wenshushu.cn)）匿名上传/下载的纯 Python SDK、命令行工具和 AI Skill。

不用账号，不用浏览器。上传后得到中国内地可直接打开的 24 小时链接；下载能解析分享链接、短链和 5 位取件码，取回原文件。

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.9%2B-green.svg)

> **免责声明**
> 本项目通过逆向网页接口实现，非官方项目，可能违反文叔叔服务条款，也可能随时因服务端改版失效。仅供学习和个人研究使用，请勿用于大流量分发或违法内容。风险自负。生产环境请使用对象存储加自有域名。
>
> This is an unofficial, reverse-engineered client for educational and personal research use. It may violate the provider's ToS and may stop working at any time.

## 功能

- A-code 请求签名用纯 Python 实现（DES-CBC + 自定义 base58 + MD5），不依赖浏览器
- 上传支持秒传和分片上传（每片 2MB，COS 预签名 PUT）
- 下载支持 `/t/<token>`、`/f/<tid>`、`c.wss.ink` 短链和 5 位取件码
- 下载支持递归目录、多文件、提取密码、`--zip` 在线打包、`--resume` 断点续传
- 所有请求带超时和重试，异常分类明确，日志里的 token 会打码
- 上传结果以 `mgrtask.file_count >= 1` 为准，避免拿到空任务的链接
- 根目录带 `SKILL.md`，CLI 输出 JSON，日志走 stderr，退出码区分错误类型

## 安装

```bash
git clone https://github.com/bobotechnology/wenshushu-transfer.git
cd wenshushu-transfer
pip install -r requirements.txt     # curl_cffi + pycryptodome
```

没有 pip 的环境：

```bash
bash scripts/fetch_vendor.sh        # 从 PyPI 下载 wheel 解包到 vendor/（已 gitignore）
```

## 快速开始

```bash
# 上传（仓库内直接运行，自动处理 PYTHONPATH）
./wss-upload 文件.zip --json

# 下载分享链接
./wss-download "https://www.wenshushu.cn/t/<token>" -o ./out --json
./wss-upload download "https://c.wss.ink/f/<tid>" -o ./out --json

# 或安装后使用
pip install .
wss-upload 文件.zip --json
wss-download "https://www.wenshushu.cn/t/<token>" -o ./out
```

下载选项：`-p/--password` 提取密码，`--file NAME` 只下指定文件（可重复），`--zip` 多文件在线打包成单个 zip，`--resume` 断点续传，`--no-overwrite` 跳过已存在文件，`--no-recursive` 不递归子目录。

下载 JSON 输出：

```json
{"ok": true,
 "results": [{"name": "hosts", "path": "out/hosts", "size": 213,
              "fid": "fId00000001", "url": "https://down.wss.show/…",
              "md5": "a3f51a033f988bc3c16d343ac53bb25f", "skipped": false}],
 "errors": []}
```

上传 JSON 输出（日志一律走 stderr）：

```json
{"ok": true,
 "results": [{"name": "文件.zip", "size": 1245406, "tid": "…", "fast": true,
              "public_url": "https://c.wss.ink/f/…",
              "social_url": "https://www.wenshushu.cn/t/…",
              "mgr_url": "…", "file_count": 1, "expires_hours": 24}],
 "errors": []}
```

Python API：

```python
from wss import WssClient, upload_file, download_share

with WssClient() as c:                     # 复用会话可以传多个文件或链接
    r = upload_file("report.pdf", client=c)
    print(r.social_url, r.file_count)      # file_count >= 1 才算成功

    got = download_share(r.social_url, "./out", client=c)
    print(got[0].path, got[0].size, got[0].md5)
```

退出码：`0` 成功，`2` 用法或输入错误，`3` 网络错误，`4` API 或协议错误（含签名被拒），`5` 超时，`6` 不支持（>1GB）。

## 作为 AI Skill 使用

仓库根目录就是一个 skill 目录，包含 `SKILL.md` 和可执行入口，符合 [agentskills.io](https://agentskills.io/specification) 规范。注意目录名需要和 frontmatter 里的 `name` 一致，clone 后请命名为 `wenshushu-transfer`。

校验：

```bash
npx -y skills-ref@0.1.5 validate .
# 或 pip install skills-ref==0.1.1 && agentskills validate .
```

把目录放到 agent 的 skills 目录（例如 `.agents/skills/wenshushu-transfer/`），agent 会按 `SKILL.md` 的说明调用：

```bash
./wss-upload <file> --json
```

## 协议流程

上传：

```
POST /ap/login/anonymous                → token
POST /ap/task/addsend   [签名头]         → tid/bid/ufileid
POST /ap/uploadv2/getupid               → upId
POST /ap/uploadv2/fast  {md5,sha1,sha1(md5hex)}
  ├─ status=1 秒传
  └─ 未命中: psurl → COS PUT × N → complete
POST /ap/ufile/getprocess 轮询至 success
POST /ap/task/copysend                  → social_url / public_url
POST /ap/task/mgrtask                   → file_count 复核
```

下载（只需要匿名 token，不需要 A-code）：

```
/t/<social_token> ──POST /ap/task/token {token}──▶ tid
/f/<tid> 或 c.wss.ink/f/<tid>（302 到 /f/<tid>）──▶ tid
5 位取件码 ──POST /ap/task/use_code {code}──▶ tid
tid ──POST /ap/task/mgrtask {tid, password, ufileid:""}──▶ boxid, ufileid（根目录）
boxid+ufileid ──POST /ap/ufile/nlist {start,bid,pid,size}──▶ fileList[fid, fname, size, type]
fid ──POST /ap/dl/sign {ufileid, type:1}──▶ data.url（down.wss.show，exp=240s）──GET──▶ 文件
```

多文件打包（`--zip`）：

```
POST /ap/ufile/zip {ids,bid,pid:"",task_type:"compress_download",compress_level:-1} → processId
POST /ap/ufile/get_zip_unzip_process {uid:"",processIds:[processId]} 轮询至 err_code==3
POST /ap/dl/sign {ufileid:processId, type:2} → data.url（archive.wenshushu.cn）→ GET
```

下载时遇到的几个坑：`X-TOKEN` 只能发一个（重复的大小写头会返回 `1004`）；`/dl/sign` 的 body 只能是 `{ufileid, type}`（多字段返回 `1003`，普通任务带 `kid` 返回 `1083`）；CDN 直链 240 秒过期，过期返回 403，支持 Range；旧端点 `/dl/zipsign` 和 `/dl/progress` 已经 404。错误码到中文提示的映射在 `wss/download.py:_ERR_HINTS`。

A-code 签名（只有 addsend 需要，逆向自混淆 SDK `verify.js` 的 `"/7QA"` 模块）：

```
key    = dual_index(str(unix_seconds)) + "000"     # 8 字节 DES 密钥，iv=key
           dual_index: 从末位取 5 个字符 c，追加 s[int(c)]   # JS: n[n[o]]
digest = md5hex(精确请求体字符串 + X-TOKEN)          # 键序敏感
A-code = base64(DES-CBC-PKCS7( base58x(utf8(digest)), key, iv ))
           base58x 字母表: 123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz
```

逆向过程记录在 [references/RE.md](references/RE.md)。

## 已知限制

- 匿名链接 24 小时后过期
- 单文件最大 1GB，更大的 6/10/14MB 分片档没有实测
- 下载直链 240 秒过期，实现里每次下载前会重新签名；匿名下载次数超限返回 `1033`（需要登录账号，未实现）；钥匙串链接 `/k/<kid>` 未支持；旧打包端点 `/dl/zipsign`、`/dl/progress` 已 404
- 没有实现 TCaptcha 过验证码（目前匿名加常规大小还没触发过）
- 服务端改版后签名可能被拒，会抛 `WssProtocolError` 并带诊断提示，按 `references/RE.md` 重新比对

## 开发

```bash
# 离线单测（不需要网络）
python -m unittest discover -s tests -v
# 网络端到端测试（会上传一个随机文件）
RUN_WSS_NETWORK=1 python -m unittest tests.test_e2e_network -v
```

## 目录结构

```
├── SKILL.md            # AI skill 说明
├── wss-upload          # 上传入口脚本（自动挂 vendor）
├── wss-download        # 下载入口脚本（等价 wss-upload download）
├── wss/                # SDK: sign protocol client upload download cli errors
├── tests/              # 签名向量、协议和下载单测、网络测试
├── references/RE.md    # 逆向记录
├── evals/evals.json    # agentskills.io 评测样例
└── scripts/fetch_vendor.sh
```

## License

[MIT](LICENSE)。本项目与文叔叔（深圳蜡笔科技）无关联。
