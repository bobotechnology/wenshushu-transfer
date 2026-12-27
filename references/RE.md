# 逆向记录

这份文档记录了上传协议、A-code 签名和下载链路的逆向过程，以及服务端改版后的排查方法。

协议或签名变化时，调用会返回退出码 4（`WssProtocolError`）。按下面的步骤重新抓一遍即可。

## 工具

- [Lightpanda](https://github.com/lightpanda-io/browser/releases)：轻量无头浏览器，单二进制，适合没有 Chromium 的环境
  - 启动：`./lightpanda serve --host 127.0.0.1 --port 9222`
- Python：`websocket-client`（CDP 通信）、`esprima`（JS AST 解析）
- 没有 pip 时可以参考 `scripts/fetch_vendor.sh` 从 PyPI 下载 wheel 解包

## 连接 CDP

Lightpanda 有几个和 Chromium 不同的地方：

1. 连接时需要 `suppress_origin=True`，否则返回 403
2. `/json/list` 是空的，需要走 browser ws，用 `Target.createTarget` 和 `Target.attachToTarget{flatten:true}` 拿 sessionId
3. Network 域不会发 `requestWillBeSent`，抓包要靠注入 hook
4. 不支持 FileReader 和 Worker，依赖它们的页面逻辑会卡住，XHR hook 不受影响

## 抓接口

用 `Page.addScriptToEvaluateOnNewDocument` 在页面脚本之前注入：

```js
window.__xlog=[];
(function(){
  const oOpen=XMLHttpRequest.prototype.open, oSend=XMLHttpRequest.prototype.send,
        oSet=XMLHttpRequest.prototype.setRequestHeader;
  XMLHttpRequest.prototype.open=function(m,u){this.__m=m;this.__u=u;this.__h={};return oOpen.apply(this,arguments)};
  XMLHttpRequest.prototype.setRequestHeader=function(k,v){this.__h[k]=v;return oSet.apply(this,arguments)};
  XMLHttpRequest.prototype.send=function(b){const self=this;
    const rec={u:this.__u,h:this.__h,b:typeof b==='string'?b.slice(0,2000):String(b),r:null};
    window.__xlog.push(rec);
    this.addEventListener('load',function(){try{rec.r=String(self.responseText).slice(0,600)}catch(e){}});
    return oSend.apply(this,arguments)};
})();
```

注意要把 headers 全部打印出来。之前只打印认识的键，漏掉了 `A-code` 和 `Req-Time` 两个签名头。

上传流程的 UI 操作：勾选 `input.ivu-checkbox-input`，点文本为「选择文件」的 span，用 `DOM.setFileInputFiles` 注入文件，点「发送」，然后轮询 `window.__xlog` 直到出现 copysend。

## 拆签名

1. 遍历 `document.scripts` 找到安全 SDK（当时是 `static.wenshushu.cn/common/verify.*.js`，UMD 导出 `window.gp`）
2. hook `setRequestHeader` 看调用栈，对比 `Object.getOwnPropertyNames(window)` 找出新增的全局对象
3. 用 `esprima.parseScript(sdk, {range:true})` 按 range 定位签名模块（当时是 webpack 模块 `"/7QA"`，导出 `{a,c}`）
4. 字符串表解码：数组加 IIFE 旋转，配自定义 base64 字母表（当时小写字母在前），再转 UTF-8
5. 修改模块源码，把中间变量挂到 `window.__dbg`，在页面里 `eval` 拿到运行时中间值
6. 用页面里的原函数逐层比对：DES 层（`gp.c`）→ base58 层 → 密钥派生层 → 端到端至少 8 组，覆盖中文、符号、引号、空 token、长短 body
7. 通过的向量写进 `tests/test_sign.py`

## 上传接口要点（2026-12 实测）

- 只有 `POST /task/addsend` 需要签名头，签名对象就是实际发送的 body 字符串，键序必须一致（用 `separators=(",",":")` 序列化，签名和发送用同一个字符串）
- 三个哈希：`cm1` = MD5，`cs1` = SHA1，`cm` = SHA1(MD5 hex)
- 秒传：fast 返回 `status=1`。分片：`psurl{ispart,fname,partnu(从1),fsize,upId}` → COS 预签名 PUT → `complete{ispart,fname,location{boxid,preid},upId}`
- copysend 之前必须轮询 `/ufile/getprocess{processId:upId}` 直到 `rst=success`，否则会得到 `file_count=0` 的空任务
- 成功只看 `mgrtask.file_count >= 1`
- 匿名加常规大小没有触发 TCaptcha；触发时页面会带 `C-Ticket: ticket,randstr` 头重试（本项目未实现）
- `user-agent error:-N` 的 N 是分层校验码：-1 缺少 Accept-Language，-3 格式错误，-4 签名头缺失或无效。和 UA、TLS 指纹、HTTP 版本无关

## 未实现

- >1GB 的 6/10/14MB 分片档位
- TCaptcha 过验证码
- 登录态和会员长有效期链接

## 下载接口（2026-12 实测）

链接形态（`parse_share_link`）：

- `https://www.wenshushu.cn/t/<social_token>`（16 位）→ `POST /task/token {token}` → `data.tid`
- `https://www.wenshushu.cn/f/<tid>`（11 位）或 `https://c.wss.ink/f/<tid>`（302 到 `/f/<tid>`）→ tid 直接使用
- 5 位取件码 → `POST /task/use_code {code}` → `data.tid`
- 钥匙串 `/k/<kid>` 未实现

主流程：

```
POST /task/mgrtask {tid, password, ufileid:""}  → boxid, ufileid(根目录), need_pwd, notDownload, file_count, file_size, expire
POST /ufile/nlist {start,sort:{name:asc},bid:boxid,pid:ufileid,options:{uploader:"true"},size:50}
     → data.fileList[].{fid, fname, size, type}（type=1 文件 / 2 目录；递归用目录 fid 作 pid；分页 start+=len）
POST /dl/sign {ufileid:fid, type:1}  → data.url（down.wss.show，cdn_sign + exp=240 + response-content-disposition）
GET data.url  → 200 直下（无需 X-TOKEN/Cookie/Referer；支持 Range；etag=文件 MD5；过期 403）
```

在线打包（`--zip`）：

```
POST /ufile/zip {ids:[fid...], bid:boxid, pid:"", name:"", task_type:"compress_download", compress_level:-1} → data.processId
POST /ufile/get_zip_unzip_process {uid:"", processIds:[processId]}   # uid 可以为空串但字段必须存在
     → data.list[0].err_code: 0/2 进行中, 3 完成, 其他错误；rst 文案；name/length
POST /dl/sign {ufileid:processId, type:2} → data.url（archive.wenshushu.cn，无 exp 参数）
```

已知问题：

- `X-TOKEN` 只能发一个：session 默认带空的 `X-TOKEN: ""`，再叠加小写 `x-token` 会发两个头，返回 `1004 not has token`
- `/dl/sign` 的 body 只能是 `{ufileid, type}`；带 `bid`、`tid` 等字段返回 `1003 params parse error`；普通任务带 `kid` 返回 `1083 TR_TIPS160`；对目录 ID 调用返回 `1501`
- `/dl/zipsign`、`/dl/progress`、`/dl/zipdonesign` 已 404，打包走 `/ufile/zip`
- `/ufile/list` 对共享任务返回空，列文件要用 `/ufile/nlist`
- 错误码：`1033` 匿名下载次数超限需要登录，`1013` 过期销毁，`1066` 次数用完，`1088` 任务不存在，`1085` 文件不存在，`1086` bid 非法，`1004` token 缺失或无效

## 429 限流排查（2026-12）

- 触发原因：逆向期间对 `/ap/*` 短时间内发了约 88 个 POST，之后 `/ap/login/anonymous` 和所有 `/ap/*` 都返回 HTTP 429（空 body，`server: auok/1.21.4.2`，`x-cache: BYPASS`）。同一个 IP 下 `/`、`/t/...`、`/ag/*`、`static.wenshushu.cn` 仍然 200
- 排查过 UA、Accept-Language、Origin/Referer、`Prod`、`dev_info` 格式、TLS 指纹（curl_cffi 的 chrome/safari/firefox）、Cookie、HTTP/2、不同端点，结果都一样，属于出口 IP 级别的冷却
- 和官方 SPA 的差异：SPA 在 `actInitUser` 里先读本地存储的 token，没有时才调用 `/login/anonymous`；原来 `upload_file()` 每个文件都调用 `cli.login()`，已改成 `login_if_needed()`
- 离线单测不触网，只有 `RUN_WSS_NETWORK=1` 才跑 e2e
