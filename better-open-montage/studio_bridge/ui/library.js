const gallery = document.querySelector('#gallery');
const feature = document.querySelector('#feature');
const search = document.querySelector('#search');
const scope = document.querySelector('#scope');
const count = document.querySelector('#count');
const start = document.querySelector('#new-project');
const dialog = document.querySelector('#create-dialog');
const mode = document.querySelector('#mode');
const title = document.querySelector('#project-title');
const createError = document.querySelector('#create-error');
const close = document.querySelector('#close-create');
const submit = document.querySelector('#make-project button[type=submit]');
const formatter = new Intl.DateTimeFormat('zh-CN', {year:'numeric',month:'short',day:'numeric'});
let projects = [];
let requestId = 0;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function link(href,text,className) {
  const element = node('a',text,className);
  element.href = href;
  return element;
}

function resumeState() {
  try { return JSON.parse(localStorage.getItem('openmontage.last') || 'null'); }
  catch { return null; }
}

function route(project) {
  return '/p/' + encodeURIComponent(project.project_id);
}

function editRoute(project, resume) {
  const path = '/studio/openmontage/' + encodeURIComponent(project.project_id);
  if (resume?.id !== project.project_id) return path;
  const query = new URLSearchParams();
  if (resume.plan) query.set('plan',resume.plan);
  if (resume.scene) query.set('scene',resume.scene);
  return path + (query.size ? '?'+query : '');
}

function still(project, featured = false) {
  const picture = node('div', '', 'cover');
  const source = featured ? project.studio_poster || project.poster : project.poster;
  if (source) {
    const image = document.createElement('img');
    image.src = '/thumb/' + encodeURIComponent(project.project_id) + '/' +
      source.split('/').map(encodeURIComponent).join('/') + (featured ? '?w=960' : '?w=640');
    image.alt = '';
    image.width = 1280;
    image.height = 720;
    image.loading = featured ? 'eager' : 'lazy';
    if (featured) image.fetchPriority = 'high';
    image.addEventListener('error', () => image.remove());
    picture.append(image);
  }
  return picture;
}

function projectInfo(project) {
  if (project.studio_review_due) return '等待审阅';
  if (project.studio_pending) return '有待制作的修订';
  const stage = {research:'资料研究',proposal:'方案',script:'脚本',scene_plan:'分镜',
    assets:'素材',edit:'剪辑',compose:'合成',publish:'发布'}[project.active_stage];
  if (stage) return stage + '进行中';
  const types = {cinematic:'电影叙事','documentary-montage':'纪实混剪','animated-explainer':'动画解说',animation:'动画'};
  const kind = types[project.pipeline_type] || '项目归档';
  return project.render_count ? kind+' · '+project.render_count+' 个成片' : kind;
}

function render() {
  const focus = document.activeElement;
  const focusedLink = (feature.contains(focus) || gallery.contains(focus)) && focus?.getAttribute('href');
  const term = search.value.trim().toLocaleLowerCase();
  const status = scope.value;
  const filtered = projects.filter(project => {
    const text = (project.title + ' ' + project.project_id).toLocaleLowerCase();
    return text.includes(term) && (status==='all' || (status==='review' ? project.studio_review_due : project.studio_pending));
  });
  const resume = resumeState();
  const recent = filtered.find(project=>project.project_id===resume?.id);
  const focal = !term && status==='all' && (recent || filtered.find(project=>project.poster&&project.render_count) || filtered[0]);
  feature.replaceChildren();
  if (focal) {
    const card = node('article', '', 'spotlight');
    const copy = node('div', '', 'spotlight-copy');
    copy.append(node('h2', focal.title), node('p', projectInfo(focal), 'meta'));
    const actions = node('div', '', 'spotlight-actions');
    actions.append(link(editRoute(focal,resume), recent ? '继续制作' : '进入审片台', 'studio-cta'));
    const visual = link(editRoute(focal,resume),'','spotlight-visual');
    visual.setAttribute('aria-label','审片 · ' + focal.title);
    visual.append(still(focal,true));
    copy.append(actions);
    card.append(copy,visual);
    feature.append(card);
  }
  const items = filtered.map(project => {
    const card = node('article', '', 'project');
    const poster = link(editRoute(project,resume),'','project-image');
    poster.setAttribute('aria-label','进入审片 · '+project.title+' · '+project.project_id);
    poster.append(still(project));
    const body = node('div', '', 'project-body');
    const heading = node('h3', project.title);
    const date = project.last_activity ? formatter.format(project.last_activity*1000)+' · ' : '';
    const info = node('p',projectInfo(project)+' · '+date+project.project_id,'meta');
    const buttons = node('div','','project-links');
    buttons.append(link(editRoute(project,resume),'进入审片','project-edit'),link(route(project),'制作看板','project-board'));
    body.append(heading,info,buttons);
    card.append(poster,body);
    return card;
  });
  gallery.replaceChildren(...items);
  if (!items.length) gallery.append(node('p', term || status!=='all' ? '没有匹配的项目。' : '项目目录暂时为空。'));
  count.textContent = filtered.length + ' 个项目';
  if (focusedLink) {
    const matching = [...document.querySelectorAll('#feature a, #gallery a')]
      .find(candidate=>candidate.getAttribute('href')===focusedLink && candidate.textContent===focus.textContent);
    (matching || search).focus({preventScroll:true});
  }
}

async function refresh() {
  const stamp = ++requestId;
  try {
    const response = await fetch('/api/projects', {cache:'no-store'});
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (stamp===requestId && (JSON.stringify(result)!==JSON.stringify(projects) || gallery.getAttribute('aria-busy')==='true')) {
      projects = result;
      render();
    }
  } catch {
    if (stamp===requestId && !projects.length) gallery.replaceChildren(node('p', '项目库暂时无法读取。刷新页面后重试。'));
  } finally {
    if (stamp===requestId) gallery.setAttribute('aria-busy', 'false');
  }
}

search.addEventListener('input', render);
scope.addEventListener('change', render);
document.querySelector('.filter').addEventListener('submit', event => event.preventDefault());
start.addEventListener('click',()=>{createError.textContent='';dialog.showModal();});
close.addEventListener('click',()=>dialog.close());
dialog.addEventListener('cancel',event=>{if(submit.disabled)event.preventDefault();});
dialog.addEventListener('close',()=>start.focus({preventScroll:true}));
document.querySelector('#make-project').addEventListener('submit',async event=>{
  event.preventDefault();
  if (submit.disabled) return;
  const name = title.value.trim();
  if (!name) {
    createError.textContent = '请填写片名。';
    title.focus();
    return;
  }
  const independent = ['image','html'].includes(mode.value);
  submit.disabled = true;
  close.disabled = true;
  createError.textContent = '';
  try {
    const response = await fetch(independent ? '/studio/api/projects' : '/api/openmontage/projects',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(independent ? {type:mode.value,title:name} : {pipeline:mode.value,title:name}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || result.error || '创建失败，请重试。');
    location.assign(independent ? '/studio/projects/'+encodeURIComponent(result.uuid) : '/p/'+encodeURIComponent(result.project_id));
  } catch (err) {
    createError.textContent = err.message;
    submit.disabled = false;
    close.disabled = false;
  }
});
refresh();
const events = new EventSource('/api/library/events');
events.onmessage = event => {
  try { if (['hello','change'].includes(JSON.parse(event.data).type)) void refresh(); } catch {}
};
