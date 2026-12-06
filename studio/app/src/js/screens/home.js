// Home (開始介面): the first screen after the splash. New video, open a project, recent projects with covers,
// unfinished videos, background jobs and the detected environment — all from the real database and the backend's
// cached detection (home_status never probes; live GPU numbers come from the monitor samples already streaming).
import { t, fmtDate } from '../i18n.js';
import { h, mount, btn, loading, errorBox, empty, toast, toastError, progress } from '../ui.js';
import { icon } from '../icons.js';
import { call, fileSrc, hasTauri, NotReady } from '../api.js';
import { store, on, setProject, refreshProjects, monitorHistory } from '../store.js';
import { registerSheet } from './projects.js';

const STATUS = {
  draft: ['尚未開始', 'idle'], queued: ['排隊中', 'waiting'], running: ['製作中', 'running'], waiting_agent: ['等待 Agent', 'waiting'],
  paused: ['已暫停', 'paused'], paused_limit: ['額度暫停', 'paused'], needs_merge: ['需要手動合併', 'paused'],
  succeeded: ['完成', 'done'], failed: ['失敗', 'failed'], canceled: ['已取消', 'failed'],
};
const pill = (s) => { const [l, k] = STATUS[s] || [s, 'idle']; return h('span', { class: `st-pill ${k}` }, t(l)); };

function cover(src, label) {
  return h('div.cover.home-cover', src ? h('img', { src: fileSrc(src), alt: '', loading: 'lazy', onerror: (e) => e.target.remove() }) : null,
    h('span.ep', label));
}

function initials(name) {
  const s = String(name || '').trim();
  return (/^[\x00-\x7f]/.test(s) ? s.split(/[\s_-]+/).map((w) => w[0]).join('').slice(0, 2) : s.slice(0, 2)).toUpperCase() || 'P';
}

async function openFolder(ctx) {
  let path = null;
  try { path = await call('pick_folder', { title: t('選擇專案資料夾') }); } catch (e) {
    if (e instanceof NotReady) return toastError(e);
    return registerSheet(ctx); // no native folder dialog on this platform: type the path
  }
  if (!path) return;
  try {
    const p = await call('project_register', { path });
    await refreshProjects(); setProject(p.id);
    toast(t('已開啟專案：{x}', { x: p.name }), 'ok');
    ctx.rerender();
  } catch (e) { toastError(e); }
}

/** GPU / VRAM line: the monitor's last sample when it exists (no new GPU query), else the cached detection. */
function gpuLine(env) {
  const s = monitorHistory[monitorHistory.length - 1];
  const g = (env.gpus || [])[0];
  if (!g) return { name: t('未偵測到'), vram: t('未偵測到'), ok: false };
  let vram = g.vramMiB ? t('{n} MiB 專用', { n: g.vramMiB }) : g.sharedMiB ? t('統一記憶體 {n} GiB', { n: Math.round(g.sharedMiB / 1024) }) : t('未偵測到');
  if (s && s.gpu && s.gpu.vramUsedMiB != null && s.gpu.vramTotalMiB) vram = t('已用 {u} / {n} MiB', { u: s.gpu.vramUsedMiB, n: s.gpu.vramTotalMiB });
  return { name: g.name, vram, ok: true };
}

function envRow(label, value, state, sub) {
  return h('div.home-env-row', h('span', { class: `home-led ${state}` }), h('div.grow',
    h('div.k', label), h('div.v', { title: value }, value), sub ? h('div.caption.muted', sub) : null));
}

// measured WebGL renderer is a real GPU: judged by the renderer name (older gpu-check.json files carry a stale or no `backend`)
const SOFTWARE_GL = /SwiftShader|Basic Render|WARP|llvmpipe|softpipe|Software Rasterizer/i;
const hwRenderer = (r) => (r.webgl ? !SOFTWARE_GL.test(r.webgl) : r.webglBackend === 'hardware');

function envCard(env) {
  const g = gpuLine(env);
  const v = env.voice;
  const r = env.render;
  const voiceOk = v && v.python && v.model;
  const rows = [
    envRow(t('GPU'), g.name, g.ok ? 'ok' : 'off', (env.gpus || []).length > 1 ? t('另有 {n} 張 GPU', { n: env.gpus.length - 1 }) : null),
    envRow(t('顯示記憶體'), g.vram, g.ok ? 'ok' : 'off'),
    envRow(t('AI 配音引擎'), v ? (voiceOk ? 'CosyVoice 3' : t('未偵測到')) : t('先選擇專案'), voiceOk ? 'ok' : v ? 'warn' : 'off',
      v ? [voiceOk ? t('模型已安裝') : !v.python ? t('找不到 Python 環境') : t('找不到模型'), v.whisper ? t('Whisper 已安裝') : t('Whisper 未安裝'),
        t('裝置：{x}', { x: v.device === 'apple' ? 'Apple GPU' : v.device === 'gpu' ? 'CUDA' : 'CPU' })].join('・') : null),
    envRow(t('渲染環境'), r ? (r.webgl ? r.webgl : r.browser ? t('尚未實測') : t('未偵測到')) : t('先選擇專案'),
      r ? (hwRenderer(r) ? 'ok' : r.webgl ? 'warn' : 'off') : 'off',
      r ? [r.encoder ? t('編碼器：{x}', { x: r.encoder }) : t('編碼器：尚未實測'), r.measuredAt ? t('實測於 {x}', { x: fmtDate(Date.parse(r.measuredAt), { dateStyle: 'medium', timeStyle: 'short' }) }) : null].filter(Boolean).join('・') : null),
  ];
  return h('section.home-card.home-env', h('header', h('h3', t('環境狀態')), btn(t('診斷'), { small: true, onClick: () => location.hash = '#/diagnostics/doctor' })),
    h('div.col', rows), env.detectError ? h('div.caption.muted', env.detectError) : null);
}

function jobsCard() {
  const box = h('section.home-card.home-jobs');
  const paint = () => {
    const q = store.queue || {};
    const running = q.running || [];
    mount(box, h('header', h('h3', t('背景工作')), h('span.caption.muted', t('執行中 {r}・等待 {q}', { r: running.length, q: q.queued || 0 })),
      btn(t('佇列'), { small: true, onClick: () => location.hash = '#/queue/jobs' })),
    running.length ? h('div.col', running.map((j) => h('div.home-job',
      h('div.row', h('span.grow.ellipsis', { title: j.label }, j.label || j.kind), h('span.caption.mono', `${Math.round((j.progress || 0) * 100)}%`)),
      progress(j.progress || 0, 'info'),
      j.progressText ? h('div.caption.muted.ellipsis', j.progressText) : null)))
      : h('div.home-quiet', icon('check'), h('span', t('沒有正在執行的工作'))));
  };
  paint();
  return { el: box, paint };
}

export default {
  id: 'home', title: '首頁', icon: 'home',
  async render(ctx) {
    ctx.toolbar(t('首頁'), '', []);
    if (!hasTauri) return mount(ctx.content, h('div.page', empty(t('未連接 Studio 後端'), t('開始介面需要 Studio 後端的專案資料。'), 'plug')));
    const recent = h('div', loading(2));
    const unfinished = h('div');
    const rail = h('aside.home-rail', loading(3));
    const jobs = jobsCard();
    const root = h('div.home.home-enter',
      h('section.home-hero',
        h('div.home-mark', h('span', 'P')),
        h('div.home-titles',
          h('div.home-eyebrow', 'Pikara Science Studio'),
          h('h1', t('今天要做什麼科普影片？')),
          h('p.muted', t('從主題開始一支新影片，或回到進行中的專案。'))),
        h('div.home-actions',
          btn(t('新增影片'), { kind: 'primary', icon: 'plus', onClick: () => ctx.go('create') }),
          btn(t('開啟既有專案'), { icon: 'folder', onClick: () => openFolder(ctx) }),
          h('div.home-links',
            h('button.linkish', { type: 'button', onclick: () => ctx.go('status') }, icon('track'), h('span', t('製作狀態'))),
            h('button.linkish', { type: 'button', onclick: () => ctx.go('settings') }, icon('gear'), h('span', t('設定')))))),
      h('div.home-body', h('div.home-main', unfinished, recent), rail));
    mount(ctx.content, root);

    let data;
    try { data = await call('home_status', { projectId: store.projectId }); }
    catch (e) { if (ctx.alive()) mount(recent, errorBox(e, () => ctx.rerender())); return; }
    if (!ctx.alive()) return;

    // unfinished videos
    const un = data.unfinished || [];
    mount(unfinished, un.length ? h('section.home-section',
      h('header', h('h2', t('繼續未完成的影片')), h('span.caption.muted', t('{n} 部', { n: un.length }))),
      h('div.home-strip', un.map((x) => h('button.home-resume', { type: 'button', onclick: () => { if (x.projectId) setProject(x.projectId); ctx.go('status'); } },
        cover(x.cover, (x.episode || '').toUpperCase()),
        h('div.home-resume-body',
          h('div.tt', x.title || (x.episode || '').toUpperCase()),
          h('div.row', pill(x.status), h('span.caption.muted.ellipsis', t(x.stageLabel || ''))),
          progress(x.progress || 0, x.status === 'failed' ? 'fail' : 'info'))))))
      : null);

    // recent projects
    const ps = data.projects || [];
    mount(recent, h('section.home-section',
      h('header', h('h2', t('最近的專案')), h('span.caption.muted', t('{n} 個專案', { n: ps.length }))),
      ps.length ? h('div.home-grid', ps.map((p) => h('button.home-project', { type: 'button', title: p.rootPath, 'aria-current': p.id === store.projectId ? 'true' : null,
        onclick: () => { setProject(p.id); ctx.go(p.latest ? 'status' : 'projects/folders'); } },
        cover(p.latest && p.latest.cover, p.latest ? (p.latest.episode || '').toUpperCase() : initials(p.name)),
        h('div.home-project-body',
          h('div.tt.ellipsis', p.name),
          h('div.caption.muted', p.modifiedMs ? t('修改於 {x}', { x: fmtDate(p.modifiedMs) }) : t('修改日期未知')),
          h('div.row', p.latest ? pill(p.latest.status) : h('span.st-pill.idle', t('尚無影片')),
            !p.exists ? h('span.caption.fail-text', t('找不到資料夾')) : null)))))
        : empty(t('還沒有專案'), t('開啟一個影片專案資料夾，或用「新增影片」建立第一支影片。'), 'folder',
          btn(t('開啟既有專案'), { kind: 'primary', icon: 'folder', onClick: () => openFolder(ctx) }))));

    // right rail: jobs (live from queue events) + environment (cached detection + monitor samples)
    const env = data.environment || {};
    const envBox = h('div', envCard(env));
    mount(rail, jobs.el, envBox);
    ctx.cleanup(on('queue', () => jobs.paint()));
    ctx.cleanup(on('job', () => jobs.paint()));
    // VRAM line follows the monitor (already streaming every 2 s); repaint at most every 10 s
    let lastEnv = 0;
    ctx.cleanup(on('monitor', () => { if (Date.now() - lastEnv > 10000) { lastEnv = Date.now(); mount(envBox, envCard(env)); } }));
  },
};
