// 抖音投稿
//
// 与视频号的关键差异：
// - 普通 DOM，没有微前端，选择器正常可用
// - 话题必须从下拉里选，可靠做法是「输入 #话题名 后按 Enter」（下拉首项即精确匹配）
// - 「暂存离开」不可靠：点完回上传页，内容管理和首页都找不到草稿，等于没存
// - 发布时会触发短信二次验证，这是平台级真人验证，脚本无法越过
//
// 所以默认 MODE=stage：填好一切并停住，最后由用户点发布 + 输验证码。
//
// 封面编辑器是图层式（2026-12-07 实测）：面板有「设置横封面 / 设置竖封面」两个 tab，
// 真正的上传控件是 input.semi-upload-hidden-input 的第 2 个（第 1 个是「生成参考图」），
// 「完成」按钮随 tab 换位。旧版按「任意 image input + 任意完成按钮」必然失败，已重写。

const CFG = typeof PARAMS !== 'undefined' ? PARAMS : null
if (!CFG) {
  console.error('缺少 PARAMS。请用 release.sh 调用。')
  process.exit(10)
}

const EXIT = {
  OK: 0, PARAM: 10, DEP: 11, SPACE: 12, AUTH: 20, ACCOUNT: 22, UPLOAD: 30,
  FORM: 40, TOPIC: 50, COVER: 60, SUBMIT: 70, HUMAN: 75, VERIFY: 80, INTERNAL: 90,
}

// 账号锁定：默认关闭（CFG.accounts.enforce=false），开启后账号不符就不进填表流程。
const ACC = CFG.accounts || { enforce: false, names: [], id: null }

let TASK = null
const t0 = Date.now()

function log(msg) { cliLog('[douyin] ' + msg) }
function elapsed() { return ((Date.now() - t0) / 1000).toFixed(1) + 's' }

// 失败时自动带一页现场，避免 FAILED 块里 detail 是空 {} 只能靠猜。
// 任何阶段都可能失败（含空间没开出来），所以这里必须全包 try/catch。
async function pageDiag() {
  try {
    var r = await js(`(() => {
      var b = document.body.innerText || ''
      var dlgs = [...document.querySelectorAll('[role=dialog],.modal,[class*=dialog]')]
        .filter(function (e) { return e.getBoundingClientRect().width > 0 })
        .map(function (e) { return (e.innerText || '').trim().slice(0, 160) })
        .filter(Boolean).slice(0, 4)
      return { url: location.href, tail: b.slice(-500), dialogs: dlgs }
    })()`)
    return r && !r.__err ? r : null
  } catch (e) { return null }
}

async function fail(step, code, exitCode, message, detail, whatNow) {
  var d = detail || {}
  var diag = await pageDiag()
  if (diag) {
    d.url = diag.url
    d.tail = diag.tail
    if (diag.dialogs && diag.dialogs.length) d.dialogs = diag.dialogs
  }
  const lines = ['', '=== FAILED ===']
  lines.push('platform : 抖音')
  lines.push('step     : ' + step)
  lines.push('code     : ' + code)
  lines.push('exit     : ' + exitCode)
  lines.push('message  : ' + message)
  lines.push('detail   : ' + JSON.stringify(d).slice(0, 900))
  lines.push('what_now :')
  ;(whatNow || []).forEach(function (s, i) { lines.push('  ' + (i + 1) + '. ' + s) })
  if (TASK) {
    lines.push('space    : ' + TASK.id + '（页面已保留）')
    lines.push('takeover : ego-browser nodejs -e "await claimTaskSpace(' + TASK.id + ')"')
    lines.push('cleanup  : ego-browser nodejs -e "await completeTaskSpace(' + TASK.id + ', { keep: false })"')
  }
  lines.push('=== END FAILED ===')
  lines.push('')
  // console.error 走 stderr 且进程被杀时缓冲会丢，加 stdout 直写兜底
  try { process.stdout.write(lines.join('\n') + '\n') } catch (e) { /* ignore */ }
  console.error(lines.join('\n'))
  if (TASK && !CFG.keepOnFail) {
    try { await completeTaskSpace(TASK.id, { keep: false }) } catch (e) { /* ignore */ }
  }
  process.exit(exitCode)
}

const TITLE_SEL = 'input[placeholder="填写作品标题，为作品获得更多流量"]'
const EDITOR_SEL = '.zone-container.editor-kit-container'

// ── 封面：图层编辑器，横 4:3 + 竖 3:4 双封面 ───────────────────────
// 2026-12-07 实测的三个坑，旧实现每个都踩了：
//   1. 「生成参考图」和「上传封面」共用 semi-upload-hidden-input，第 1 个是错的
//   2. 「设置横封面 / 设置竖封面」是步骤切换，投图前不切 tab 会投到错误画布
//   3. 底部「完成」随步骤换位（横步骤 x≈1109 其实是「设置横封面」），按坐标点会切回去
async function clickTextAny(texts) {
  const box = await js(`(() => {
    const want = ${JSON.stringify(texts)}
    const cands = [...document.querySelectorAll('button, div, span, a')].filter(function (e) {
      const t = (e.innerText || '').trim()
      return want.indexOf(t) >= 0 && e.getBoundingClientRect().width > 0
    })
    if (!cands.length) return { __err: 'not_found' }
    const el = cands[cands.length - 1]
    el.scrollIntoView({ block: 'center' })
    const r = el.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })()`)
  if (!box || box.__err) return false
  await cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: box.x, y: box.y, button: 'none' })
  await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x: box.x, y: box.y, button: 'left', clickCount: 1 })
  await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x: box.x, y: box.y, button: 'left', clickCount: 1 })
  return true
}

async function clickTextExact(text, preferTop) {
  var box = await js(`(() => {
    var want = ${JSON.stringify(text)}
    var cands = [...document.querySelectorAll('button, div, span, a')].filter(function (e) {
      return (e.innerText || '').trim() === want && e.getBoundingClientRect().width > 0
    })
    if (!cands.length) return { __err: 'not_found' }
    var el = ${preferTop ? `cands.reduce(function (a, b) {
      return b.getBoundingClientRect().y < a.getBoundingClientRect().y ? b : a
    })` : 'cands[cands.length - 1]'}
    var r = el.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })()`)
  if (!box || box.__err) return false
  await cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: box.x, y: box.y, button: 'none' })
  await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x: box.x, y: box.y, button: 'left', clickCount: 1 })
  await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x: box.x, y: box.y, button: 'left', clickCount: 1 })
  return true
}

async function coverInputNodeId() {
  try {
    var doc = await cdp('DOM.getDocument', { depth: -1, pierce: true })
    var r = await cdp('DOM.querySelectorAll', {
      nodeId: doc.root.nodeId,
      selector: 'input.semi-upload-hidden-input'
    })
    var ids = r.nodeIds || []
    log('封面上传控件 ' + ids.length + ' 个')
    // 第 1 个是「生成参考图」，第 2 个才是「上传封面」；只剩 1 个时降级用它
    return ids.length > 1 ? ids[1] : (ids[0] || null)
  } catch (e) { return null }
}

async function uploadCoverFile(filePath) {
  var nodeId = await coverInputNodeId()
  if (!nodeId) {
    if (!await clickTextAny(['上传封面', '上传图片', '本地上传'])) return 'no_upload_entry'
    await wait(1.5)
    nodeId = await coverInputNodeId()
  }
  if (!nodeId) return 'no_image_input'
  try {
    await cdp('DOM.setFileInputFiles', { files: [filePath], nodeId: nodeId })
    return 'ok'
  } catch (e) {
    return 'upload_error:' + ((e && e.message) || '')
  }
}

async function setDouyinCover(vertical, horizontal) {
  if (!vertical && !horizontal) return 'no_cover_file'
  if (!await clickTextAny(['设置封面', '编辑封面', '更换封面'])) return 'no_cover_entry'
  await wait(2.5)
  var panel = await js(`(() => {
    var b = document.body.innerText || ''
    return { open: b.indexOf('设置横封面') >= 0 || b.indexOf('上传封面') >= 0 }
  })()`)
  if (!panel || !panel.open) return 'no_cover_panel'

  var plan = []
  if (horizontal) plan.push({ tab: '设置横封面', file: horizontal, name: '横' })
  if (vertical) plan.push({ tab: '设置竖封面', file: vertical, name: '竖' })
  for (var i = 0; i < plan.length; i++) {
    // 每步都显式切 tab：面板默认停在横步骤，直接投竖图会投到横画布
    if (!await clickTextExact(plan[i].tab, true)) return 'no_tab_' + plan[i].name
    await wait(1.5)
    var r = await uploadCoverFile(plan[i].file)
    if (r !== 'ok') return plan[i].name + '_' + r
    await wait(3)
  }

  // 「完成」只在竖步骤出现；按文字精确定位，别复用坐标（会点回「设置横封面」）
  if (!await clickTextExact('完成')) return 'no_confirm_btn'
  await wait(3)
  var chk = await js(`(() => {
    var b = document.body.innerText || ''
    return {
      closed: b.indexOf('设置横封面') < 0 && b.indexOf('上传封面') < 0,
      h: b.indexOf('横封面') >= 0,
      v: b.indexOf('竖封面') >= 0,
      bad: /封面检测未通过|封面不符合|请重新设置封面/.test(b),
      tail: b.slice(-260)
    }
  })()`)
  if (!chk || !chk.closed) return 'panel_not_closed'
  if (chk.bad) return 'cover_check_failed'
  return 'ok' + (chk.h && chk.v ? '_dual' : '')
}

async function caretToEnd() {
  return js(`(() => {
    const z = document.querySelector('${EDITOR_SEL}')
    if (!z) return { __err: 'no_editor' }
    const inner = z.querySelector('[contenteditable="true"]') || z
    inner.focus()
    const r = document.createRange()
    r.selectNodeContents(inner)
    r.collapse(false)
    const s = window.getSelection()
    s.removeAllRanges()
    s.addRange(r)
    return { ok: true }
  })()`)
}

// 复用/新建任务空间。上次失败保留的现场归属会回到 user，
// useOrCreateTaskSpace 按设计不会擅自接管，这里给明确出路而不是落到 E_UNEXPECTED。
async function acquireSpace(name) {
  if (CFG.spaceId) {
    const id = Number(CFG.spaceId)
    if (!id) {
      await fail('task-space', 'E_SPACE_ID_INVALID', EXIT.PARAM,
        'SPACE_ID 不是数字: ' + CFG.spaceId, {}, ['传数字，例如 SPACE_ID=65'])
    }
    try {
      TASK = await claimTaskSpace(id)
      log('接管空间 ' + id + '  ' + elapsed())
      return TASK
    } catch (e) {
      await fail('task-space', 'E_SPACE_CLAIM_FAILED', EXIT.SPACE,
        'SPACE_ID=' + id + ' 接管失败：' + e.message, {},
        ['确认这个 id 是否正确、空间是否已被关闭',
         '不确定就不传 SPACE_ID，让脚本新建一个（旧空间需先关掉）'])
    }
  }

  try {
    TASK = await useOrCreateTaskSpace(name)
    log('空间 ' + TASK.id + '  ' + elapsed())
    return TASK
  } catch (e) {
    const m = /id (\d+)/.exec(e.message || '')
    const oldId = m ? m[1] : '<id>'
    await fail('task-space', 'E_SPACE_OWNED', EXIT.SPACE,
      '同名任务空间已存在且归属用户，未擅自接管（通常是上次失败保留的现场）',
      { message: e.message, existingSpace: oldId },
      ['复用那个现场（页面还在、内容也在）：命令前加 SPACE_ID=' + oldId + ' 重跑',
       '丢弃旧现场：ego-browser nodejs -e "await completeTaskSpace(' + oldId + ', { keep: false })"',
       '两个都不做会一直卡在这一步'])
  }
}

// 作品数基线。发布后必须 +1 才算成功：只看标题会在「同标题原地重跑」时误判。
async function readWorkCount() {
  try {
    var r = await js(`(() => {
      var b = document.body.innerText || ''
      var m = b.match(/作品[^0-9]{0,4}[(]([0-9]+)[)]/)
      return m ? Number(m[1]) : null
    })()`)
    return r
  } catch (e) { return null }
}

// ---------- 账号锁定（防发错号） ----------

// 抖音创作者中心顶栏只渲染头像图，DOM 里没有昵称文本（2026-12-10 实测），
// 所以直接问自家的用户信息接口：/web/api/media/user/info/ → user.nickname / uid / sec_uid。
// 该接口用页面已有 cookie，不需要额外凭据；读不到就按「读不到」处理。
async function checkAccount() {
  let got = null
  try {
    got = await js(`(async () => {
      try {
        const r = await fetch('https://creator.douyin.com/web/api/media/user/info/', { credentials: 'include' })
        const j = await r.json()
        const u = (j && j.user) || {}
        return { nick: u.nickname || '', uid: u.uid || '', sec: u.sec_uid || '' }
      } catch (e) { return { err: String(e && e.message || e) } }
    })()`)
  } catch (e) {
    got = null
  }
  const actual = got || {}
  const want = ACC.names || []
  const idOk = ACC.id ? [actual.uid, actual.sec].filter(Boolean).includes(ACC.id) : null
  const label = actual.nick || (actual.uid ? 'uid ' + actual.uid : '未读到')

  if (!ACC.enforce) {
    log('账号（未锁定，仅提示）: ' + label)
    return
  }
  if (idOk === true || (idOk === null && actual.nick && want.includes(actual.nick))) {
    log('账号锁定：通过（' + label + '）')
    return
  }
  if (!actual.nick) {
    await fail('account', 'E_ACCOUNT_UNREADABLE', EXIT.ACCOUNT,
      '账号锁定已开启，但读不到抖音账号信息（user/info 接口没返回昵称）',
      { url: (await pageInfo()).url, err: actual.err || null },
      ['确认窗口里已登录抖音创作者中心',
       '接口可能改版：改 douyin.mjs 里 checkAccount 的 URL 或字段',
       '要临时放行：ACCOUNT_ENFORCE=0 重跑，或把 config.json 的 accounts.enforce 改为 false'])
  }
  await fail('account', 'E_ACCOUNT_MISMATCH', EXIT.ACCOUNT,
    '抖音账号与本地配置不符：期望「' + (want.join(' / ') || ACC.id || '未配置') + '」，实际「' + label + '」',
    { expect: { names: want, id: ACC.id }, actual },
    ['在 ego 窗口里切到正确的抖音号再重跑（本地配置 accounts.expected.douyin）',
     '或临时放行：ACCOUNT_ENFORCE=0 ... bash release.sh',
     '确认要换号：更新 config.json 的 accounts.expected.douyin'])
}

async function main() {
  log('开始，模式=' + CFG.mode)

  TASK = await acquireSpace('publish douyin video')
  // SPACE_ID / resume / finish 复用现场时，绝不 Page.reload：抖音 passport 登录态撑不过刷新，
  // 且刷新会清空已填好的标题/描述/话题。
  const RESUMED = !!(CFG.spaceId || CFG.resume || CFG.finish)

  await openOrReuseTab('https://creator.douyin.com/creator-micro/content/upload', { wait: true, timeout: 35 })
  if (!RESUMED) {
    await cdp('Page.reload', { ignoreCache: false })
    await wait(12)
  } else {
    log('复用现场：跳过 Page.reload')
    await wait(2)
  }

  const info = await pageInfo()
  if (/login|passport/i.test(info.url)) {
    await fail('auth', 'E_AUTH_EXPIRED', EXIT.AUTH, '抖音未登录', { url: info.url },
      ['让用户在 ego-lite 窗口里扫码登录抖音',
       '登录是用户操作，会触发 task space 接管',
       '用户回复 continue 后 claimTaskSpace(' + TASK.id + ') 接管再重跑'])
  }

  // 登录态 OK 之后、上传/填表之前先校验账号（发错号会留一条要手工删的作品）
  await checkAccount()

  // 发布前抓作品数基线（只在全新流程做；复用现场时已经传完，去 manage 会丢内容）。
  let baselineCount = null
  if (!CFG.finish && !RESUMED) {
    baselineCount = await readWorkCount()
    if (baselineCount === null) {
      // 编辑页侧栏没显示作品数：去作品列表抓一次再回来。此时还没上传，导航安全。
      await cdp('Page.navigate', { url: 'https://creator.douyin.com/creator-micro/content/manage' })
      await wait(6)
      baselineCount = await readWorkCount()
      await cdp('Page.navigate', { url: 'https://creator.douyin.com/creator-micro/content/upload' })
      await wait(10)
    }
    log('发布前作品数: ' + (baselineCount === null ? '未读到（核验降级为标题匹配）' : baselineCount))
  } else {
    log('复用现场/FINISH：无发布前作品数基线，核验降级为标题匹配')
  }

  // 上传。复用现场时若已在编辑页，跳过投递，避免重复上传撞 E_UPLOAD_TIMEOUT。
  let skipFill = false
  if (RESUMED) {
    const inEditor = await js(`!!document.querySelector('${TITLE_SEL}')`)
    if (inEditor) {
      skipFill = true
      log('复用现场：编辑页内容已在，跳过上传与重复填表')
      await wait(2)
    }
  }
  if (CFG.finish) {
    if (!skipFill) {
      await fail('finish', 'E_FINISH_NOT_IN_EDITOR', EXIT.FORM,
        'FINISH=1 要求现场已经停在填好的编辑页，当前却是上传页', {},
        ['先跑一次 MODE=stage 把内容填好，再带 SPACE_ID=<id> FINISH=1 MODE=publish 续跑',
         '或去掉 FINISH=1 正常重跑'])
    }
    log('FINISH 模式：不重传、不重填，只补封面 + 发布 + 核验')
  }

  if (!skipFill) {
    const hasInput = await js(`!!document.querySelector('input[type="file"]')`)
    if (!hasInput) {
      await fail('upload', 'E_NO_FILE_INPUT', EXIT.DEP, '上传页没有文件输入', {},
        ['接管确认页面是否停在投稿页', '若已登录仍无输入框，可能改版，需更新选择器'])
    }
    await uploadFile('input[type="file"]', CFG.video)
    log('已投递文件 ' + elapsed())

    let editorReady = false
    for (let i = 0; i < 20; i++) {
      await wait(5)
      if (await js(`!!document.querySelector('${TITLE_SEL}')`)) { editorReady = true; break }
    }
    if (!editorReady) {
      await fail('upload', 'E_EDITOR_TIMEOUT', EXIT.UPLOAD, '上传后没进编辑页（100 秒）', {},
        ['检查视频格式与体积', '重跑一次'])
    }
    await wait(5)
    log('进入编辑页 ' + elapsed())
  }

  // ── 编辑页出现 ≠ 上传完成（2026-11-09 实测） ──────────────────
  // 78MB 原件时编辑页 24 秒就渲染出来，但页面仍显示「已上传 15MB/23MB」。
  // 此时点发布会跳到 content/manage?enter_from=publish，看着像成功，
  // 实际作品数纹丝不动。必须等到「取消上传 / 已上传 xx MB」全部消失。
  // 判据按 2026-12-07 实测修正：只认上传相关文案，泛化的「\d+%」会把
  // 「发文助手·检测中 95%」误判成还在上传，白等 119 秒后误报 E_UPLOAD_NOT_FINISHED。
  // 真正的上传进度文案是「已上传 15MB/23MB」（空格、无冒号），必须单独匹配。
  let uploadDone = !!CFG.finish   // FINISH 现场已传完，跳过这段判据
  if (!CFG.finish) {
  for (let i = 0; i < 40; i++) {
    const st = await js(`(() => {
      const b = document.body.innerText || ''
      const busy = /上传中|正在上传|取消上传|已上传\\s*[\\d.]+\\s*MB|视频处理中/.test(b)
      const failed = /上传失败|上传出错|上传异常/.test(b)
      const m = b.match(/[^\\n]{0,12}(上传|转码)[^\\n]{0,12}/g)
      return { busy: busy, failed: failed, progress: m ? m.slice(0, 3).join(' | ') : null }
    })()`)
    if (st.failed) {
      await fail('upload', 'E_UPLOAD_FAILED', EXIT.UPLOAD,
        '页面报上传失败，不要继续点发布', { progress: st.progress },
        ['检查视频格式与体积', '先查网络和上传状态，优先重试原片'])
    }
    // 至少轮询 4 轮：刚投递完页面可能还没渲染出「上传中」，第一轮就判完成会重现假成功。
    if (!st.busy && i >= 3) {
      uploadDone = true
      log('上传提示已消失，判定上传完成 ' + elapsed())
      break
    }
    if (i % 5 === 0) log('等待上传完成… ' + (st.progress || '页面中'))
    await wait(3)
  }
  if (!uploadDone) {
    await fail('upload', 'E_UPLOAD_NOT_FINISHED', EXIT.UPLOAD,
      '等不到上传完成信号，此时点发布会「假成功」', {},
      ['不要点发布；确认页面里已无「已上传 xx/xx MB」「取消上传」',
       '检查网络和平台限额，必要时按上传指引制作副本'])
  }
  }

  // 标题（30 字上限）
  const title = (CFG.title || '').slice(0, 30)
  if (title.length < (CFG.title || '').length) log('⚠ 标题超 30 字，已截断')
  if (title && !skipFill) {
    await fillInput(TITLE_SEL, title)
    await wait(1.2)
    const got = await js(`(() => {
      const el = document.querySelector('${TITLE_SEL}')
      return el ? el.value : null
    })()`)
    if (got !== title) {
      await fail('fill-title', 'E_TITLE_NOT_APPLIED', EXIT.FORM, '标题写入不一致',
        { expected: title, got: got }, ['重跑；反复失败则接管手填'])
    }
    log('标题: ' + title)
  }

  // 描述
  if (CFG.desc && !skipFill) {
    const f = await js(`(() => {
      const z = document.querySelector('${EDITOR_SEL}')
      if (!z) return false
      z.click()
      const inner = z.querySelector('[contenteditable="true"]') || z
      inner.focus()
      return true
    })()`)
    if (!f) {
      await fail('fill-desc', 'E_EDITOR_MISSING', EXIT.FORM, '找不到作品描述编辑器', {},
        ['页面可能改版，接管确认'])
    }
    await cdp('Input.insertText', { text: CFG.desc })
    await wait(1.5)
    const len = await js(`(() => {
      const z = document.querySelector('${EDITOR_SEL}')
      return z ? (z.innerText || '').length : 0
    })()`)
    if (len < 10) {
      await fail('fill-desc', 'E_DESC_NOT_APPLIED', EXIT.FORM, '描述写入失败', { len: len }, ['重跑'])
    }
    log('描述 ' + len + ' 字')
  }

  // 话题：输入 #话题 后按 Enter，下拉首项即精确匹配
  // 用 el.click() 或 CDP 点坐标都会选错（沙箱/坐标偏移），Enter 是唯一可靠方式
  const topics = CFG.topics || []
  const added = []
  const getTags = async () => await js(`(() => [...document.querySelectorAll('span[style*="rgba(1, 118, 247"]')].map(function (e) { return e.innerText }))()`)
  // 复用现场时只核对已挂标签，绝不往描述末尾再插一次（会追加纯文本/换行）
  if (skipFill) {
    const have = (await getTags()) || []
    for (const t of topics) { if (have.indexOf('#' + t) >= 0) added.push(t) }
  }
  for (const topic of (skipFill ? [] : topics)) {
    // 幂等：复用现场时已挂上的话题直接跳过，避免重复插入纯文本
    const before = await getTags()
    if (before && before.indexOf('#' + topic) >= 0) { added.push(topic); continue }
    await caretToEnd()
    await wait(0.4)
    await cdp('Input.insertText', { text: ' #' + topic })
    await wait(3)
    await pressKey('Enter')
    await wait(1.3)
    const after = await getTags()
    if (after && after.indexOf('#' + topic) >= 0) added.push(topic)
  }
  const missing = topics.filter(function (t) { return added.indexOf(t) < 0 })
  log('话题 ' + added.length + '/' + topics.length + (added.length ? ': ' + added.join(' ') : ''))
  if (missing.length) {
    // 话题挂不上只少一个流量入口，不该让整条发布失败。
    // 实测「课本没教的事」在抖音下拉里没有精确匹配，Enter 后只留纯文本。
    // 注意别用退格去清它：编辑器里标签是整体一个单元，退格会连已挂标签一起删。
    log('⚠ 未挂上的话题（降级继续发布）: ' + missing.join(' '))
    console.log('topics_missing: ' + missing.join(' '))
  }

  // 封面：抖音封面编辑器是图层式，这里做「尽力而为」的上传尝试，
  // 任一步失败只告警不阻断（人工可补），成功与否都会打印结果。
  let coverState = 'not_requested'
  if (CFG.coverVertical || CFG.coverHorizontal) {
    const r = await setDouyinCover(CFG.coverVertical, CFG.coverHorizontal)
    coverState = r
    log('封面: ' + r + (r.indexOf('ok') === 0 ? '' : '（未生效，发布前可人工设置）'))
  }

  await requireAudience(true)
  if (CFG.mode === 'stage' || CFG.mode === 'draft') {
    // release.sh 承诺「draft 在抖音退化为 stage」。旧实现没这个分支，
    // 会一路走到底真的点「发布」——草稿模式发出正片是最危险的静默行为。
    if (CFG.mode === 'draft') {
      log('⚠ 抖音没有可靠的草稿箱接口，MODE=draft 按 stage 处理，未提交')
    }
    console.log('\n=== OK (stage) ===')
    console.log('内容已就绪，未提交。')
    console.log('cover    : ' + coverState)
    console.log('space    : ' + TASK.id)
    console.log('takeover : ego-browser nodejs -e "await claimTaskSpace(' + TASK.id + ')"')
    console.log('')
    if (CFG.contentRisk !== 'standard') {
      console.log('仅限自己可见，提交前重新核实权限。不支持时停止。')
      return
    }
    console.log('下一步由人完成：')
    console.log('  1. 滚到页面底部点「发布」')
    console.log('  2. 会弹出短信验证码，输入手机收到的 6 位数字')
    console.log('  3. 点「验证」完成发布')
    console.log('  ⚠ 不要刷新页面，抖音一刷新内容就清空')
    return
  }

  // 发布前等平台自检完成。封面刚传完时按钮会短暂禁用，此时点发布会跳 manage
  // 却作品数纹丝不动（2026-12-07 实测）。最多等 30 秒，读不到文案就只告警。
  let precheck = null
  for (let i = 0; i < 15; i++) {
    precheck = await js(`(() => {
      var b = document.body.innerText || ''
      return {
        ok: /封面效果检测通过|作品未见异常|检测通过/.test(b),
        bad: /封面检测未通过|封面不符合|请重新设置封面|存在违规/.test(b),
        tail: b.slice(-300)
      }
    })()`)
    if ((precheck && precheck.bad) || (precheck && precheck.ok)) break
    await wait(2)
  }
  if (precheck && precheck.bad) {
    await fail('submit', 'E_PRECHECK_FAILED', EXIT.FORM,
      '发布前平台自检未通过，此时点发布会假成功',
      { coverState: coverState, tail: precheck.tail },
      ['看页面尾部红字，补齐后重新核实可见范围再发布', '封面问题可用 FINISH=1 续跑补封面再发'])
  }
  log(precheck && precheck.ok ? '发布前自检通过' : '⚠ 未等到「检测通过」文案，继续发布但风险升高')

  // mode=publish：尝试点发布，遇到验证就交给用户
  await js(`(() => { window.scrollTo(0, document.body.scrollHeight); return true })()`)
  await wait(1.5)
  const box = await js(`(() => {
    const btn = [...document.querySelectorAll('button')].find(function (b) {
      return (b.innerText || '').trim() === '发布' && b.getBoundingClientRect().width > 0
    })
    if (!btn) return { err: 'no_btn' }
    btn.scrollIntoView({ block: 'center' })
    const r = btn.getBoundingClientRect()
    const cx = Math.round(r.x + r.width / 2)
    const cy = Math.round(r.y + r.height / 2)
    // 坐标必须在视口内：CDP 点击落在视口外会静默失效（或命中别的元素），
    // 表现是「点了 → 跳到 manage → 作品却没发出」。
    const inView = cx > 0 && cy > 0 && cx < window.innerWidth && cy < window.innerHeight
    return { x: cx, y: cy, disabled: !!btn.disabled, inView: inView,
             tail: (document.body.innerText || '').slice(-160) }
  })()`)
  if (!box || box.err) {
    await fail('submit', 'E_NO_PUBLISH_BTN', EXIT.SUBMIT, '找不到发布按钮', {},
      ['接管滚到底部确认'])
  }
  // 按钮禁用时点击无效，但页面可能仍会跳转，制造「假成功」（2026-11-10 实测）
  if (box.disabled) {
    await fail('submit', 'E_PUBLISH_BTN_DISABLED', EXIT.FORM,
      '发布按钮是禁用的，点了也不会提交', { tail: box.tail },
      ['看页面尾部有没有未通过的校验（封面 / 必填项 / 原创声明）',
       '补齐后重新核实可见范围，未确认不得提交'])
  }
  // 视口检查只在 CDP 兜底路径才需要：选择器点击不受视口高度影响。
  // 优先选择器点击：长页面里 CDP 坐标即使 scrollIntoView 也可能落到视口外，
  // 2026-12-07 实测坐标点击制造了「假成功」，改按钮 class 一次就过。
  var pubSel = await js(`(() => {
    var b = [...document.querySelectorAll('button')].find(function (e) {
      return (e.innerText || '').trim() === '发布' && e.getBoundingClientRect().width > 0
    })
    if (!b || !b.classList.length) return null
    return 'button.' + [...b.classList].join('.')
  })()`)
  var clickedBy = null
  if (pubSel) {
    await requireAudience()
    try {
      await click(pubSel, { label: 'publish' })
      clickedBy = 'selector'
      log('发布按钮已点（选择器）')
    } catch (e) {
      log('选择器点击失败，退回 CDP 坐标: ' + ((e && e.message) || ''))
    }
  }
  if (!clickedBy) {
    if (!box.inView) {
      await fail('submit', 'E_PUBLISH_BTN_OUT_OF_VIEW', EXIT.SUBMIT,
        '选择器点击失败，且发布按钮坐标不在视口内，点击会落空', { x: box.x, y: box.y },
        ['接管确认页面高度是否变了', '重跑一次会重新定位'])
    }
    await cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: box.x, y: box.y, button: 'none' })
    await wait(0.2)
    await requireAudience()
    await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x: box.x, y: box.y, button: 'left', clickCount: 1 })
    await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x: box.x, y: box.y, button: 'left', clickCount: 1 })
    clickedBy = 'cdp'
  }
  await wait(6)

  const verify = await js(`(() => {
    const m = document.querySelector('.second-verify-mask')
    return { needVerify: !!m && m.offsetParent !== null, text: m ? (m.innerText || '').slice(0, 100) : null }
  })()`)

  if (verify.needVerify) {
    await fail('submit', 'E_HUMAN_VERIFY_REQUIRED', EXIT.HUMAN,
      '抖音要求短信二次验证，脚本无法越过', { dialog: verify.text },
      ['让用户在 ego-lite 窗口里输入手机收到的验证码并点「验证」',
       '这是平台级真人验证，任何自动化都绕不过',
       '验证完成后在作品列表确认是否发出'])
  }

  let info2 = await pageInfo()
  if (info2.url.indexOf('post/video') >= 0) {
    // 选择器点击 / CDP 坐标都可能只是「看上去点到了」：按钮有 class、也可见、日志报成功，
    // 但 React 侧不触发提交，页面原地不动。2026-12-10 两个路径都失效，换成 DOM
    // el.click() 一次就跳转了，所以这里补一次兜底重试，别直接判失败。
    log('发布后未跳转，改用 DOM el.click() 兜底重试一次')
    const retry = await js(`(() => {
      const btn = [...document.querySelectorAll('button')].find(function (b) {
        return (b.innerText || '').trim() === '发布' && b.getBoundingClientRect().width > 0
      })
      if (!btn) return 'no_btn'
      btn.click()
      return 'clicked'
    })()`)
    if (retry === 'clicked') {
      await wait(6)
      info2 = await pageInfo()
      if (info2.url.indexOf('post/video') < 0) log('DOM el.click() 兜底后已跳转: ' + info2.url)
    }
  }
  if (info2.url.indexOf('post/video') >= 0) {
    await fail('verify', 'E_PUBLISH_UNCONFIRMED', EXIT.VERIFY,
      '点了发布但页面没跳转（选择器 + 坐标 + DOM 三种点法都试过），也没看到验证弹窗', {},
      ['不要立即重发，先去作品列表确认',
       '接管截图看是否有其他校验提示（封面检测、必填项）'])
  }

  // ── 发布后核验：URL 跳到 manage 页 ≠ 真的发出去 ──────────────
  // 实测会跳到 content/manage?enter_from=publish，但作品数纹丝不动。
  // 跳转过来的 manage 页还可能带着旧列表缓存，先站内点一次「内容管理」
  // 重拉（不刷新页面、不掉登录态），否则会把「已经发出」误判成失败。
  const navBox = await js(`(() => {
    const a = [...document.querySelectorAll('a,div,span,li')].find(function (e) {
      return (e.innerText || '').trim() === '内容管理' && e.getBoundingClientRect().width > 0
    })
    if (!a) return null
    const r = a.getBoundingClientRect()
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
  })()`)
  if (navBox) {
    await cdp('Input.dispatchMouseEvent', { type: 'mouseMoved', x: navBox.x, y: navBox.y, button: 'none' })
    await wait(0.3)
    await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x: navBox.x, y: navBox.y, button: 'left', clickCount: 1 })
    await wait(0.12)
    await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x: navBox.x, y: navBox.y, button: 'left', clickCount: 1 })
    log('已点「内容管理」重拉列表')
    await wait(4)
  }

  const want = (CFG.title || '').slice(0, 12)
  let confirmed = false
  let count = null
  for (let i = 0; i < 12; i++) {
    await wait(2.5)
    const r = await js(`(() => {
      const b = document.body.innerText || ''
      const m = b.match(/作品[^0-9]{0,4}[(]([0-9]+)[)]/)
      return { has: b.indexOf(${JSON.stringify(want)}) >= 0,
               count: m ? Number(m[1]) : null, url: location.href }
    })()`)
    count = r.count
    // 同标题原地重跑时「标题出现」会命中旧作品，必须靠作品数 +1 才认。
    // 复用现场没有基线时降级为标题匹配，并在 OK 块标明 verified: title。
    var countOk = baselineCount === null || (count !== null && count > baselineCount)
    if (r.has && countOk) {
      confirmed = true
      log('作品列表已出现《' + want + '》，作品数 ' + count + '（发布前 ' + baselineCount + '）')
      break
    }
    if (r.has && !countOk) {
      log('⚠ 标题出现但作品数没增加（' + baselineCount + ' → ' + count + '），继续等列表刷新')
    }
  }
  if (!confirmed) {
    await fail('verify', 'E_PUBLISH_UNCONFIRMED', EXIT.VERIFY,
      '页面已跳转但作品列表里没找到新增作品（多半是上传没完成就点了发布）',
      { workCountBefore: baselineCount, workCountAfter: count, coverState: coverState, clickedBy: clickedBy },
      ['不要立即重发，先刷新作品列表确认',
       '若确认未发出，优先重试原片，必要时按上传指引制作副本',
       '现场已保留，可接管继续补'])
  }

  console.log(CFG.contentRisk === 'standard' ? '\n=== OK (published) ===' : '\n=== OK (submitted_pending_visibility) ===')
  console.log('url      : ' + info2.url)
  console.log('work_count: ' + count + (baselineCount === null ? '' : ' (before ' + baselineCount + ')'))
  console.log('verified : ' + (baselineCount === null ? 'title' : 'count+1'))
  console.log('cover    : ' + coverState)
  console.log('space    : ' + TASK.id)
  if (missing.length) console.log('topics_missing: ' + missing.join(' '))
  return
}

// ego-browser 的 stdin 走 node:internal/vm，不支持顶层 await（会报 SyntaxError
// 且被包装成 exit 90、一行输出都没有）。必须用 IIFE 包装，正常完成路径显式退出。
;(async () => {
  try {
    await main()
  } catch (e) {
    await fail('internal', 'E_UNEXPECTED', EXIT.INTERNAL, String((e && e.message) || e),
      { stack: String((e && e.stack) || '').split('\n').slice(0, 3).join(' | ').slice(0, 300) },
      ['未预期异常，通常是页面改版或连接中断', '接管截图确认'])
  }
  process.exit(0)
})()
