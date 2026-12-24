;(async () => {
  const assert = (value, message) => { if (!value) throw new Error(message) }
  const blocked = async f => {
    try { await f() } catch (e) {
      assert(e.message === 'E_SELF_ONLY_UNVERIFIED', e.message)
      return
    }
    throw new Error('unexpected release')
  }
  let root = document.body
  const page = {
    evaluate: expr => (0,eval)(expr),
    mouse: { click: (x,y) => (root === document.body ? document : root).elementFromPoint(x,y).click() }
  }
  const radios = '<div><span>谁可以看</span><label><input name="scope" type="radio" checked>公开</label>' +
    '<label><input name="scope" type="radio">好友可见</label>' +
    '<label><input name="scope" type="radio">仅自己可见</label></div>'
  for (const platform of ['douyin','xhs','channels']) {
    document.body.innerHTML = '<p>仅自己可见</p><wujie-app></wujie-app>'
    root = platform === 'channels' ? document.querySelector('wujie-app').attachShadow({mode:'open'}) : document.body
    const verify = set => requirePrivatePage(page, platform, set)
    root.innerHTML = radios
    await blocked(() => verify(false))
    await verify(true)
    assert(root.querySelectorAll('input')[2].checked, 'self not selected')
    await verify(false)
    root.querySelectorAll('input')[1].click()
    await blocked(() => verify(false))
    root.innerHTML = radios.replace('仅自己可见','仅粉丝可见')
    await blocked(() => verify(true))
    root.innerHTML = radios.replace('>仅自己可见', ' disabled checked>仅自己可见')
    await blocked(() => verify(true))
    root.innerHTML = '<div><p>谁能看</p><div role="radio" aria-checked="true">公开</div>' +
      '<div role="radio" aria-checked="true">仅我可见</div></div>'
    await blocked(() => verify(false))
    root.querySelector('[role=radio]').setAttribute('aria-checked','false')
    await verify(false)
    root.innerHTML = radios + radios
    await blocked(() => verify(true))
    root.innerHTML = '<div contenteditable="true">' + radios + '</div>'
    await blocked(() => verify(true))
    root.innerHTML = '<p>仅自己可见</p>'
    await blocked(() => verify(true))
  }
  root = document.body
  root.innerHTML = '<div><label>可见范围</label><button role="combobox" aria-controls="choices" aria-expanded="false">公开可见</button></div>' +
    '<div id="choices" role="listbox" hidden><div role="option">仅我可见</div></div>'
  const button = root.querySelector('button'), menu = root.querySelector('#choices')
  button.onclick = () => { button.setAttribute('aria-expanded','true'); menu.hidden = false }
  menu.onclick = () => { button.setAttribute('aria-expanded','false'); button.innerText='仅我可见'; menu.hidden=true }
  await requirePrivatePage(page, 'xhs', true)
  assert(button.innerText === '仅我可见','dropdown')
  await blocked(() => confirmSelfOnly((() => {let n=0;return () => n++?'unknown':'self'})(), null, async()=>{}, true))
  document.body.innerText='PASS'
})().catch(e => { document.body.innerText='FAIL '+e.stack })
