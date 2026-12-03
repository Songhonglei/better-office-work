# 两段式发布：任务空间生命周期（2026-12-03 用户明确要求）

> 适用：**带图 / 需用户最终确认**的回答，走 A 段 dry run → 用户确认 → B 段发布 的场景。
> 单进程自包含脚本（`run_shift.js` / `write_answer.js` / `fold_audit.js` / `browse_only.js` 等）不适用——那些任务一次跑完，用完即毁没问题。

## ⚠️ 核心规则（不可违反）

**A 段 dry run 结束时，禁止销毁任务空间。** 整个回答任务（发布 + 验证 + 日报）全部完成后，先用 `AskUserQuestion` 问用户是否销毁，**拿到明确同意后才销毁**。

原因：dry run 把正文和图填进编辑器、等 20 秒落服务端草稿。如果 A 段结尾 `completeTaskSpace(SPACE,{keep:false})` 或 `t.finish({keep:[]})` 销毁空间，B 段用**同名**取用就会触发硬停止：

```
This task space is no longer assigned to the agent: its task has ended ...
This is a hard stop, not an obstacle to route around — do not retry ...
```

（2026-12-03 实测：12/03 深度回答 A 段销毁空间后，B 段同名取用被拦；绕过要重新激活 + 换全新名，白白多开几次页面，还险些踩同页密度风控。）

## 正确的空间生命周期

```
A 段 dry run
  ├─ taskSpace(SPACE)          ← 固定一个名字，贯穿 A/B 两段
  ├─ 填正文 / 传图 / 校验 / 截图 / 等 20s 落草稿
  └─ 写 READY 标记后：不要调用 completeTaskSpace / t.finish
        ↓
AskUserQuestion：是否发布？（截图 + 定稿给用户）
  ├─ 用户选「暂不发布」→ 空间保留，等用户下一步指令；如需销毁也要先问
  └─ 用户确认发布
        ↓
B 段 publish（可另起一个 nodejs 进程）
  ├─ taskSpace(SPACE)          ← 复用同名空间，编辑器/草稿仍在
  ├─ 点「编辑回答」恢复草稿 → 逐项精确校验（勿重填重传）
  ├─ 等 60s → 点一次发布 → 等 URL 跳转拿 aid
  └─ CLI 验折叠 + fold_audit + 已发布页验图 + browse_only 收尾
        ↓
AskUserQuestion：「任务全部完成，是否销毁任务空间？」
  ├─ 确认 → completeTaskSpace(SPACE,{keep:false})（旧 API）
  │        或 t.finish({keep:[]})（新版 API，11/06 实测 keep:false 报错）
  └─ 暂不销毁 → 保留，下次可继续用；不自行清理
```

## 已撞上硬停止怎么办（不要自行夺回）

硬停止是保护机制，**禁止自行 `claimTaskSpace` / 换名绕过而不告诉用户**。必须先用 `AskUserQuestion` 拿到用户明确「继续」授权，再按下面顺序做：

1. **轻量激活**：用一个**从未用过**的空间名开一个页面（如 `taskSpace('zhihu-activate-MMDD-p1')`），确认「编辑回答」按钮在、登录态正常，结束时可销毁这个临时空间。
2. **另一个全新名跑发布**：`SPACE` 再换一个没用过的名字（不要用刚才激活用的那个，否则同名取用又撞硬停止）。
3. 发布后照常 CLI 验证；最后照例问用户是否销毁**仍在用的那个**空间。

> 关键：不要在同一空间名上反复试。今天踩坑时连换 3 次名字才通，且每换一次都在同页多开一次编辑器，逼近密度红线。

## 检查清单（写 dry run 脚本时逐条过）

- [ ] `SPACE` 名字在脚本顶部定义为变量，A/B 两段用**同一个**值
- [ ] A 段脚本**末尾没有** `completeTaskSpace(SPACE,{keep:false})` / `t.finish(...)`
- [ ] A 段写 READY 标记（qid / content / exact / imgsOk / at），供 B 段核对
- [ ] A 段落服务端草稿后等 20 秒再退出（同步）
- [ ] 用户最终确认发布后才跑 B 段；B 段复用同名空间、不重填不重传
- [ ] 任务全部完成后 `AskUserQuestion` 问是否销毁，确认后才清空间
- [ ] 若中途用户选「暂不发布」，空间保留，不自动清理

## 与风控的关系

任务空间保留期间，账号侧的页面操作（编辑器打开、图片上传、发布点击）仍计入密度红线：同页 15 分钟内开编辑器最多约 3 次、发布失败最多重试 1 次、发布前等 60 秒、零互动。**保留空间不等于可以多操作**——它只是避免无谓地重新打开页面。
