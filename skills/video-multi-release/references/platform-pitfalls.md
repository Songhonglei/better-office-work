# 平台踩坑（现行结论）

改选择器、排查「点了没反应 / 报了奇怪的码 / 上传显示完成但内容丢了」时读这一份。

这里是 **2026-11 之后逐次实测的现行结论**，也是「操作判据」的唯一真源——`platform-specs.md`
只管硬参数（尺寸/时长/编码/TTS 契约/ego 环境），不再写判据，两份不会打架。
完整 code↔exit 对照见 [error-handling.md](error-handling.md)，脚本行为细节见 [release-behavior.md](release-behavior.md)。

每条只留「判据 + 为什么」，不写修法——修法在脚本里。

### 渲染（hyperframes）

- **gsap 外链必须内联。** 模板里的 `<script src="assets/vendor/gsap.min.js">` 在 hyperframes 渲染时必挂：
  `SUB_TIMELINE_SCRIPT_FAILURE` + `TypeError: Cannot read properties of null (reading 'timeline')`——
  sub-timeline 脚本先于外链库执行。`rebuild.sh` 第 2 步已自动内联，手动渲染前要自己做。
- **Chrome 路径要显式指。** 默认的 chrome-headless-shell 常报 `All providers failed`。
  设 `HYPERFRAMES_BROWSER_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`，
  任意版本 Chrome 都能走 screenshot capture。`rebuild.sh` 已内置回退。

### 视频号（wujie 微前端，坑最多）

- **内容全在 `wujie-app` 的 shadowRoot 里**，`document.querySelector` 一律失效。上传文件走
  CDP `DOM.getDocument({pierce:true})` 拿 nodeId 再 `DOM.setFileInputFiles`。
- **`el.click()` 不触发事件**，必须 `Input.dispatchMouseEvent` 派发真实鼠标事件。
- **滚动后必须重新取坐标。** 「发表」常在首屏外（实测 `y=1268`，视口 756）。
  `scrollIntoView()` 之后不能立刻 `getBoundingClientRect()`——`scroll-behavior: smooth` 下拿到的还是滚动**前**的位置，
  CDP 就点在了屏幕外。表现极具迷惑性：点了没反应、页面不跳，只报 `E_PUBLISH_UNCONFIRMED`(80)，
  容易误判成「平台拒发」。正确顺序：`scrollIntoView({block:'center',behavior:'instant'})` → 等 1.2s
  → 重取 rect → 校验 `top>=0 && bottom<=innerHeight` → 再点。`channels.mjs` 的 `clickByText()` 已实现，
  视口外返回 `out_of_view` 而非盲点。
- **二维码在 iframe 里，且要等 9 秒。** 登录页 DOM 只有 logo，码在
  `open.weixin.qq.com/connect/qrconnect` 的 iframe（208×208）。`Page.reload {ignoreCache:true}` 后
  **6 秒截图是带循环箭头的模糊占位**，看着像失效，其实没渲染完；等满 9 秒才可扫。
  点 iframe 中心不会刷新，只能整页重载。
- **必须有人在場。** 码约 5 分钟过期，扫完还要在手机上点「确认登录」。实测三次「生成码 → 等 5 分钟」全部超时。
  所以视频号**不能进无人值守的定时流程**。另外 ego 里微信号有时先显示「微信快捷登录」，
  点了报「加载失败」（缺微信客户端），要点「使用其他头像、昵称或账号」切回二维码。
- **「未登录」必须早于「wujie 缺失」判断。** 登录页本身没有 `wujie-app`，先查 wujie 会把未登录
  误报成 `E_WUJIE_MISSING`(11)，`what_now` 跟着指向查网络。现在的顺序是：打开 → 等 → 先判 `login` 重定向 → 再查 wujie。
- **上传完成判定：`发表`按钮可用 && `video.duration > 0`，两个都要。** 单看 duration 会误判——
  浏览器解码本地文件立刻就有值，实测卡在 14%/90% 时已经 `>0`，日志报「上传完成 18.5s」，
  接着填文案点发表，一刷新内容全丢。单看「重新上传」也不行，那是传完之后的正常按钮。
- **别用 `sr.textContent` 搜状态词。** shadowRoot 的 textContent 会把 `<style>` 里的 CSS 一起读进来，
  CSS 本来就有 `0%` / `uploading` 字样，正则恒命中。要读文案就用
  `createTreeWalker(sr, NodeFilter.SHOW_TEXT)` 并跳过 `SCRIPT`/`STYLE` 父节点。
- **删除后重传会卡 0%。** 删 → 确认 → 重传，进度永久停 0%，只能刷新（内容清空）。没有「传错再换」这条路。
- **话题不需要下拉选。** 输入 `#话题名` 停 2 秒会自动高亮成 `span.topic`，与抖音「必须回车」、
  小红书「必须点词条」完全不同——照抄另外两家会在视频号里把话题留成纯文本。
  加话题前先把光标移到正文末尾，否则会插进句子中间。
- **成功标志是作品列表能搜到标题，不是 URL 跳转。** 点完发表会跳 `/platform/post/list`，
  但那只说明前端跳了；`channels.mjs` 会回列表按描述首句比对（短标题不一定进列表 DOM，
  按标题判会误判成没发出去）。搜不到只告警不报错，需人工确认。
- **短标题有字符白名单。** 含逗号（，）、**顿号（、）** 等非法符号时，**保存草稿/手机预览/发表三个按钮
  全部静默禁用**（`weui-desktop-btn_disabled`），输入框下方会有红字「标题包含特殊字符」，但脚本不读红字，
  依旧报 `OK (stage)`；接着 `MODE=publish` 点发表没反应 → 45 秒不跳转 → `E_PUBLISH_UNCONFIRMED`(80)。
  官方只支持书名号、引号、冒号、加号、问号、百分号、摄氏度；**逗号和顿号都用空格代替**，
  `channels.mjs` 预处理会替换逗号，**顿号 2026-12-12 实测未覆盖，仍需人工/上游改成空格**。

### 抖音

- **上传完成判据：「上传中 / 正在上传 / 取消上传 / 已上传 xxMB」全部消失，且至少过 4 轮。**
  编辑页出现 ≠ 传完——78MB 原件时编辑页 24 秒就出来，页面还显示「已上传 15MB/23MB」，
  此时点发布会跳到 `content/manage`，看着像成功、**作品数纹丝不动**。
  **别再匹配泛化 `\d+%`**：会命中「发文助手·检测中 95%」，白等 120 秒后误报失败。
  抖音没有「重新上传」这种信号，别照抄视频号那套。出现「上传失败」立即报错。
  发布前还会等平台自检文案，明确报封面未通过会拦下来。
- **话题必须回车。** 输入 `#话题名` 后 `Enter`，下拉首项就是精确匹配。`el.click()` 无效，
  CDP 点坐标会点到隔壁（列表会重排）。**补挂失败别用退格**——标签是整体单元，连按会把已挂的一起删
  （实测误删 `#历史真相`），宁可留成纯文本。
- **刷新即清空。** 内容没提交前刷新，标题描述话题全没。
- **「暂存离开」不保存。** 点完回上传页，内容管理和首页都找不到草稿，别当草稿用。
  因此 **`MODE=draft` 在抖音退化为 stage**（只准备不提交），不是真存草稿。
- **封面编辑器是图层式。** 两个 tab（设置横封面 / 设置竖封面）共用两个同 class 的上传控件，
  第 1 个是「生成参考图」、第 2 个才是「上传封面」；底部「完成」随步骤换位。
  脚本已按步骤处理（投横图 → 切竖 tab → 投竖图 → 文字定位完成 → 校验面板关闭），
  上传的图会进「生成参考图」区时说明投错控件，需要人工接管。
- **`FINISH=1` 常读到上传页，别指望它续跑（2026-12-12 实测两次）。** stage 跑完后空间里会同时有
  「编辑页 `content/post/video`」和「上传页 `content/upload`」两个 tab，`release.sh` 按 URL 命中上传页
  就判 `E_FINISH_NOT_IN_EDITOR`(40)。用 `task.cdp('Target.activateTarget', {targetId})` 把编辑页切到前台
  仍然无效（脚本自己会重新取页）。结论：**抖音一律 `MODE=stage` 交接给人**——反正发布要短信验证，
  `MODE=publish` 也过不去。交接时说明「滚到页面底部点发布、输短信码、别刷新」。
- **登录态撑不过 reload（2026-11-07 实测）。** ego 任务空间存储隔离，passport 登录后一刷新就掉回登录页，
  所以 `release.sh` 开头的 `Page.reload` 每次都会杀掉刚扫的码。用户扫码后**不要重跑 release.sh**，
  在同空间开连续会话现场驱动（`uploadFile` → `fillInput` → `Input.insertText` →
  `caretToEnd` + `#话题` + `pressKey('Enter')`）。`caretToEnd` 是 douyin.mjs 内部函数需内联，
  `fillInput/uploadFile/pressKey` 是 ego 全局可直接用。短信验证是概率性触发，命中即 exit 75。

### 小红书

- **描述里不能出现「公众号」等外部平台名称。** 2026-12-12 实测：署名写「文字改编自公众号「雨夜心灯」」
  发布后被判「笔记存在推广其他平台的内容」，处置为**限制推荐和搜索**（广告投放和蒲公英流量不受影响），
  笔记状态直接变「未通过」。把「公众号」三个字去掉、只留「文字改编自「雨夜心灯」。」重新提交即进审核。
  同一批文案发视频号/抖音没有这个问题——**一条文案三平台共用时，小红书口径最严，按它写。**
  通用红线见 [文案红线](../workflow-details.md#copy-rules)。
- **发布按钮在 closed Shadow DOM。** `<xhs-publish-btn>` 内部拿不到，`click()` 全部失效，
  只能 `host._onPublish()` / `host._onSave()`，调用前先查 `submit-disabled` / `save-disabled`。
- **自定义封面失败不再阻断（2026-11-09 实测）。** 平台改版后「编辑封面」入口会消失
  （`E_COVER_ENTRY_HIDDEN`），旧逻辑直接 exit 60，等于为一个封面放弃整条发布。现在降级为警告，
  改用平台自动生成的三张 PK 封面试选——效果反而更贴视频本身。
- **封面成功只看缩略图 CDN URL 有没有变。** 「完成」在视口外右侧，弹窗关掉不代表封面换了；
  `cover-edit-entry` 平时 `boundingRect` 是 `0×0`，必须真实鼠标 hover 到 `.cover` 左侧才渲染。
  这两条导致过「弹窗关了、封面还是旧的」，固定 wait 换成弱轮询后才稳。
- **发布后验真要进笔记管理，不能信 `published=true`。** 正确路径 `creator.xiaohongshu.com/new/note-manager`
  （少个 `r` 就是 404），且直接访问会被路由守卫踢走，必须从发布页点左侧「笔记管理」菜单进去，
  看列表第一条有没有标题 + 「审核中 / 已发布」。根路径 `/` 即使已登录也会跳 `/login`，别误判成掉线——
  判断登录态看 `/publish/publish` 是否留在原地。
- **上传必须逐个文件调 `uploadFile()`。** 批量 `DOM.setFileInputFiles` 只创建空占位：
  编辑器显示「图片编辑 10/18」但缩略图全白。视频是单文件不受影响。
  另外 `input.files.length` 判不了成功——小红书接收后立刻清空 `files`，永远读到 0。
- **草稿换浏览器就没了。** 只有真正发布过的笔记才进云端。
- **话题必须从下拉点选。** 直接插入 `#话题名` 只是纯文本。流程：输 `#话题` → 等
  `#creator-editor-topic-container` 出现 `.item` → 点 `.name` → Escape。下拉没出来重试一次（刚打完字或网络慢常见）。
- **点编辑区会被发布按钮挡住。** `click('div.tiptap')` 报 `<xhs-publish-btn> intercepts pointer events`，
  要用 `el.focus()`。
- **草稿只在本地。** 草稿箱面板改版后入口挪到右上角且点不开，验证要直读 IndexedDB
  `draft-database-v1` 的 `video-draft`/`image-draft`，按 `timeStamp` 倒序取最新
  （不能取数组末尾，主键是 draftId 字符串）。

### ego 通用

- **排障铁律：按钮整行禁用 → 先查校验，别查网络。** 第一动作是把整页（含视口外）的校验红字、必填提示
  全找出来，其次才查网络。本次曾在网络层空转一小时，实际是表单校验不过。
- **排障必须用脚本同款空间名。** `claimTaskSpace(N)` 之后要 `taskSpace('publish channels video')`
  （与脚本 acquireSpace 同名）才能连到那个 tab；挂到自己的调试空间看到的是别的 tab，会得出「内容丢了」的错误结论。
- **任务空间存储隔离。** 在空间 A 扫码登录 → 清理 A → 新开 B，登录态随 A 销毁。跨空间复用不可行；
  重跑失败发布**不要清理脚本空间**，直接同名 acquireSpace 复用。
- **位置权限弹窗会让 ego 静默交权（2026-11-05 实测）。** 小红书请求 geolocation → Chrome 弹框 →
  ego 判定需要用户 → 命令被拒、挂起后被杀（exit 90，缓冲输出全丢）。根治：退出 ego-lite 后写
  `Default/Preferences`（geolocation=2 + `creator.xiaohongshu.com:443,*` 例外 block）再重启。
  排障探针要用 `process.stdout.write` 直写，`console.log` 的缓冲在被杀时会全丢。
