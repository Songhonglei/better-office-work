// Injected before each platform script. This function also runs in the page,
// so it must not close over any Node globals or assume the text is a selection.
function inspectAudience(platform, action) {
  const roots = platform === 'channels'
    ? [...document.querySelectorAll('wujie-app')].map(e => e.shadowRoot).filter(Boolean)
    : [document]
  if (roots.length !== 1) return 'unknown'
  const root = roots[0]
  const visible = e => e && e.getClientRects().length && getComputedStyle(e).visibility === 'visible'
  const text = e => (e.innerText || '').trim().replace(/\s+/g, '')
  const self = /^(仅自己可见|仅我可见|仅自己|仅本人可见|私密[（(]仅自己可见[）)])$/
  const groupTitle = /^(谁可以看|谁能看|可见范围|可见权限|观看权限|权限设置|谁可以观看)[：:]?$/
  const headings = [...root.querySelectorAll('div,span,p,label,legend,h3,h4,dt,strong')]
    .filter(e => !e.childElementCount && visible(e) && groupTitle.test(text(e))
      && !e.closest('[contenteditable="true"],[role="textbox"]'))
  if (headings.length !== 1) return 'unknown'
  const radio = 'input[type=radio],[role=radio]'
  const trigger = '[role=combobox],button[aria-haspopup=listbox],[aria-controls][aria-expanded]'
  let section = headings[0].parentElement
  for (let depth = 0; section && depth < 4; depth++, section = section.parentElement) {
    if (section === document.body || section.querySelector('[contenteditable=true],textarea')) break
    const choices = [...section.querySelectorAll(radio)].filter(e => !e.parentElement.closest('[role=radio]'))
    const dropdown = [...section.querySelectorAll(trigger)].filter(visible)
    if (!choices.length && !dropdown.length) continue
    let target
    if (choices.length) {
      const rows = choices.map(e => {
        const input = e.matches('input') ? e : e.querySelector('input[type=radio]')
        const label = input?.labels?.[0] || e.closest('label') || e
        const selected = input ? input.checked : e.getAttribute('aria-checked') === 'true'
        const valid = input ? !input.disabled : ['true', 'false'].includes(e.getAttribute('aria-checked'))
        return {label, selected, valid: valid && visible(label) && e.getAttribute('aria-disabled') !== 'true',
                mine: self.test(text(label) || e.getAttribute('aria-label') || '')}
      })
      const mine = rows.filter(r => r.mine)
      if (mine.length !== 1 || !mine[0].valid || dropdown.length) return 'unknown'
      if (mine[0].selected) return rows.filter(r => r.selected).length === 1 ? 'self' : 'unknown'
      target = mine[0].label
    } else {
      if (dropdown.length !== 1) return 'unknown'
      const field = dropdown[0]
      if (field.disabled || field.getAttribute('aria-disabled') === 'true') return 'unknown'
      if (field.getAttribute('aria-expanded') !== 'true') {
        if (self.test((field.value || text(field)).trim())) return 'self'
        target = field
      } else {
        const list = root.getElementById(field.getAttribute('aria-controls'))
        if (!visible(list) || list.getAttribute('role') !== 'listbox') return 'unknown'
        const opts = [...list.querySelectorAll('[role=option]')].filter(e => visible(e) && self.test(text(e)))
        if (opts.length !== 1 || opts[0].getAttribute('aria-disabled') === 'true') return 'unknown'
        target = opts[0]
      }
    }
    if (action !== 'set') return 'unverified'
    target.scrollIntoView({block:'center', behavior:'instant'})
    const rect = target.getBoundingClientRect()
    const x = Math.round(rect.left + rect.width / 2), y = Math.round(rect.top + rect.height / 2)
    if (!target.contains(root.elementFromPoint(x, y))) return 'unknown'
    return {x, y}
  }
  return 'unknown'
}

async function confirmSelfOnly(inspect, tap, pause, set) {
  // A dropdown can require two distinct actions. Never click the same target twice.
  const clicked = new Set()
  for (let i = 0; i < 3; i++) {
    const state = await inspect(set && i < 2 ? 'set' : 'read')
    if (state === 'self') {
      if (set) await pause()
      if (await inspect('read') === 'self') return true
      break
    }
    if (!set || !Number.isFinite(state?.x) || !Number.isFinite(state?.y)) break
    const key = state.x + ',' + state.y
    if (clicked.has(key)) break
    clicked.add(key)
    await tap(state.x, state.y)
    await pause()
  }
  throw new Error('E_SELF_ONLY_UNVERIFIED')
}

// Reusable with the current ego-browser Page API. Does not submit the form.
async function requirePrivatePage(page, platform, set = false) {
  if (!['douyin', 'xhs', 'channels'].includes(platform)) throw new Error('E_PLATFORM')
  return confirmSelfOnly(
    action => page.evaluate('(' + inspectAudience.toString() + ')(' +
      JSON.stringify(platform) + ',' + JSON.stringify(action) + ')'),
    (x, y) => page.mouse.click(x, y, {label:'设置仅自己可见'}),
    () => new Promise(resolve => setTimeout(resolve, 450)), set)
}

async function requireAudience(set = false) {
  if (CFG.contentRisk === 'standard') return
  try {
    await confirmSelfOnly(
      action => js('(' + inspectAudience.toString() + ')(' +
        JSON.stringify(CFG.platform) + ',' + JSON.stringify(action) + ')'),
      async (x, y) => {
        for (const type of ['mousePressed', 'mouseReleased']) {
          await cdp('Input.dispatchMouseEvent', {type, x, y, button:'left', clickCount:1})
        }
      }, () => wait(0.5), set)
  } catch (err) {
    await fail('visibility', 'E_SELF_ONLY_UNVERIFIED', 41,
      '无法确认当前作品仅自己可见，停止提交', {platform:CFG.platform},
      ['在当前编辑页检查可见范围。平台不支持或不能核实就停止，不得公开后再改权限。'])
    throw err
  }
  console.log('audience_checked: self')
}
