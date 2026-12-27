# Changelog

版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。协议和签名属于逆向产物，服务端改版导致的失效按 MINOR 版本修复发布。

## [1.1.0] - 2026-12-27

### Added
- 下载链路（`wss/download.py`）：`download_share()`、`resolve_tid()`、`get_task()`、`list_files()`、`sign_download()`、`zip_task()`
  - 支持 `/t/<social_token>`、`/f/<tid>`、`c.wss.ink/f/<tid>` 短链和 5 位取件码
  - 递归列目录（`/ufile/nlist`，`type=2` 为目录，分页 50）
  - 单文件签名直链（`/dl/sign {ufileid,type:1}`，`down.wss.show`，240s 过期）流式下载
  - 多文件在线打包（`--zip`：`/ufile/zip` → 轮询 `/ufile/get_zip_unzip_process` → `/dl/sign type=2`）
  - `--password`、`--file`、`--resume`、`--no-overwrite`、`--no-recursive`
  - 错误码到中文提示的映射（`_ERR_HINTS`）
- CLI 子命令 `wss-upload download` 和独立入口 `wss-download`
- `tests/test_download.py`，e2e 增加上传下载往返测试
- `WssClient.post_raw()`、`login_if_needed()`、`get_stream()`
- `/ap/*` 返回 HTTP 429 时抛 `WssNetworkError`（退出码 3）并提示退避

### Changed
- 按 agentskills.io 规范整理：frontmatter 补齐 `license`、`compatibility`、`metadata.version`，仓库目录名改为 `wenshushu-transfer`，`docs/RE.md` 移到 `references/RE.md`，新增 `evals/evals.json`，CI 增加规范校验
- 新增 `scripts/package_skill.py`，打包 `.skill` zip（归档根为 `wenshushu-transfer/`，排除 `__pycache__`、`*.pyc`、`.DS_Store`、`evals/`、`vendor/`、`.github` 等）
- `wss/sign.py` 改为惰性导入 `Crypto.Cipher.DES`，没有 pycryptodome 时纯协议测试仍可运行
- `upload_file()` 改用 `login_if_needed()`，复用匿名 token，不再每个文件都重新登录

### Fixed
- `fetch_vendor.sh` 平台标签判断错误，macOS 上无法匹配 wheel；同时补了 Python 3.9 的版本分流
- 依赖按 Python 版本分流：3.9 用 `curl_cffi>=0.13,<0.14`，3.10+ 用 `curl_cffi>=0.17,<1.0`
- `wss/__init__.py` 改为懒加载，没有 `curl_cffi` 时 `import wss` 仍可用
- `_wait_copy_done` 超时改为抛 `WssTimeoutError`（退出码 5），不再继续 copysend 产生空任务
- 移除 `[project.urls]` 的占位配置

## [1.0.0] - 2026-12

### Added
- 纯 Python 实现 A-code 签名（DES-CBC、自定义 base58、双重索引密钥派生），用页面运行时 `window.gp.a` 比对通过
- 匿名上传流程：login/anonymous → addsend → getupid → fast → 分片上传 → getprocess → copysend → mgrtask
- 秒传和分片上传，流式哈希和分片
- CLI：`--json` 输出，日志走 stderr，退出码 0/2/3/4/5/6
- `SKILL.md`、`docs/RE.md`、`tests/`、`scripts/fetch_vendor.sh`
- GitHub Actions CI（Python 3.9/3.11/3.13）

### Fixed
- copysend 早于服务端异步挂载会产出 `file_count=0` 的空任务，增加 getprocess 轮询和 mgrtask 校验
