/* =====================================================================
   股票模型数据库 · App 逻辑
   结构：工具 → 存储 → 数据与索引 → 变更队列 → 组件 → 列表视图 → 详情视图
        → 表单弹层 → 同步/导入导出 → 路由与启动
   ===================================================================== */

/* 应用版本号：与 app/build.gradle 的 versionName 保持一致；原生桥可读取真实值 */
const APP_VERSION = '9.15.261216';
/* v5.1 起数据包拆成 kernel（启动必需）+ docs（资料正文，空闲再解），本地按 gzip 字节存 */
/* v9.11 起默认「同步链接」是固定的版本清单入口：每次同步先读清单，再按清单里的 kernel_url 下载数据。
   纯数据日更只更新清单（GitHub 仓库 liu06181993/stockdb-manifest，jsDelivr 加速），不再重新打 APK。 */
const SYNC_MANIFEST_URL = 'https://cdn.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json';
const SYNC_MANIFEST_MIRRORS = [
  SYNC_MANIFEST_URL,
  'https://fastly.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json',
  'https://gcore.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json',
  'https://gh-proxy.com/https://raw.githubusercontent.com/liu06181993/stockdb-manifest/main/manifest.json',
  'https://ghfast.top/https://raw.githubusercontent.com/liu06181993/stockdb-manifest/main/manifest.json',
  'https://raw.githubusercontent.com/liu06181993/stockdb-manifest/main/manifest.json',
];
const DEFAULT_SYNC = SYNC_MANIFEST_URL;
/* 随包内置的兜底 kernel：清单全部不可达、且本机也没记过上一次地址时才用 */
const FALLBACK_KERNEL_URL = 'https://aka.doubaocdn.com/s/cU5IrVa54q';   /* vc51 kernel · 2026-12-15 v1 数据 + 逐文件 sha256 清单（hash cd6eb859f8fb） */
/* 离线全量包（gzip NDJSON：第 1 行 kernel、第 2 行 docs，其后 47 行分片），同步失败时用「导入数据文件」选它 */
const DEFAULT_OFFLINE = 'https://aka.doubaocdn.com/s/cJTLxKRluL';  /* 离线全量包（16.28 MB，hash cd6eb859f8fb，含逐文件 sha256 清单） */
/* 上一版内置的同步地址：本地已存过设置时自动换成新地址 */
const LEGACY_SYNC = [
  'https://aka.doubaocdn.com/s/gDUPe23cRL',   /* vc47 内置 kernel（2026-12-15，hash c6a4a6125845）：vc48 起入口改为固定清单 */
  'https://aka.doubaocdn.com/s/bFLneelsVF',   /* v9.8.261214 离线全量包（hash 268f3e7ac903） */
  'https://aka.doubaocdn.com/s/3wavOUvmA5',   /* v9.8.261214 vc42 kernel（2026-12-14 v1，hash 268f3e7ac903） */
  'https://aka.doubaocdn.com/s/xhdxIS7maI',   /* v9.8.261214 离线全量包（hash 215e64d1441b） */
  'https://aka.doubaocdn.com/s/UMthVs0oZK',   /* v9.8.261214 vc43 kernel（12-14 盘前，hash 215e64d1441b） */
  'https://aka.doubaocdn.com/s/BeuNwlMUJN',   /* v9.8.261214 vc44 离线全量包（hash 425204b347b5） */
  'https://aka.doubaocdn.com/s/Qwelbm5B94',   /* 误入列表：这是 vc41 APK 地址，保留无害，仅用于比对 */
  'https://aka.doubaocdn.com/s/cQUDcBUb4i',   /* vc41 kernel（hash 58e361ded868） */
  'https://aka.doubaocdn.com/s/YXHkcJiL84',   /* vc41 离线全量包 */
  'https://aka.doubaocdn.com/s/qgtPDLut8h',   /* v9.8.261213 kernel（2026-12-11 v8，hash 218ac6b46c2d） */
  'https://aka.doubaocdn.com/s/Iex6tF6gXV',   /* v9.8.261213 离线全量包 */
  'https://aka.doubaocdn.com/s/2LPkUl8Ygu',   /* v9.7 四批交付 kernel（2026-12-11 v7，hash fa2163e35840） */
  'https://aka.doubaocdn.com/s/mq2W34p2uF',   /* v9.7 四批交付离线全量包 */
  'https://aka.doubaocdn.com/s/iWLUvwfbHC',   /* 上一版 kernel（2026-12-11 v6，hash 1fab591cbbef） */
  'https://aka.doubaocdn.com/s/pFNZfbOa3m',   /* 上一版离线全量包 */
  'https://aka.doubaocdn.com/s/dseqPM41e9',   /* v9.7 上一版 kernel（2026-12-11 v5，hash 47e1f4393bfb） */
  'https://aka.doubaocdn.com/s/EpUTTIVVRJ',   /* v9.7 上一版离线全量包 */
  'https://aka.doubaocdn.com/s/Wpg7V0oY1j',   /* v9.7 kernel（hash 2c19e3c7f2bb） */
  'https://aka.doubaocdn.com/s/mDh1EFsLvZ',   /* v9.7 离线全量包 */
  'https://aka.doubaocdn.com/s/BQtISsVJdO',   /* v9.6 kernel（hash 3d16da5c7e3c） */
  'https://aka.doubaocdn.com/s/ZviEhXy0ef',   /* v9.6 离线全量包 */
  'https://aka.doubaocdn.com/s/bvnUC7BTfB',   /* v9.6 上一包 kernel（hash f77b86819dac） */
  'https://aka.doubaocdn.com/s/TwhaVrKE9H',   /* v9.6 上一包离线包 */
  'https://aka.doubaocdn.com/s/I44yhIhI0P',   /* v9.6 上一包 kernel（hash 057d656d556a） */
  'https://aka.doubaocdn.com/s/b2bY5r4jDV',   /* v9.6 上一包离线包 */
  'https://aka.doubaocdn.com/s/bi5rXUW6l5',   /* v9.6 上一包 kernel（hash 7cdd232d5793） */
  'https://aka.doubaocdn.com/s/fUtLYvf46r',   /* v9.6 上一包离线包 */
  'https://aka.doubaocdn.com/s/31vJUCcBpv',   /* v9.5 kernel 短链：已被同名重传覆盖成 docs_url 为空的残缺包，自动切到新地址 */
  'https://aka.doubaocdn.com/s/lcakyUbB5V',   /* v9.5 离线全量包 */
  'https://aka.doubaocdn.com/s/yPTeDvZG5S',   /* v9.4 kernel */
  'https://aka.doubaocdn.com/s/oDjBVRvrRj',   /* v9.4 离线全量包 */
  'https://aka.doubaocdn.com/s/7yALrbDLIu',   /* v9.2 kernel */
  'https://aka.doubaocdn.com/s/ixJcXF1mX9',   /* v9.2 离线全量包 */
  'https://aka.doubaocdn.com/s/xaU45zCaVa',   /* v7.1 中间包 kernel */
  'https://aka.doubaocdn.com/s/XL5XtrJHj1',   /* v7.1 中间包离线全量包 */
  'https://aka.doubaocdn.com/s/QMzjd6Mu8i',   /* v7.1 首包 kernel（hash 349e9dfd70be） */
  'https://aka.doubaocdn.com/s/4K5e2CscGD',   /* v7.1 首包离线全量包 */
  'https://aka.doubaocdn.com/s/QPQmxNUpNO',   /* v6.2 kernel（hash 9ec5dc2e005d） */
  'https://aka.doubaocdn.com/s/f6lUC4SFRD',   /* v6.2 离线全量包 */
  'https://aka.doubaocdn.com/s/qrnT9wEcpZ',   /* v6.1 kernel（hash b6f414ce5031） */
  'https://aka.doubaocdn.com/s/FLzLueQVHo',   /* v6.1 离线全量包 */
  'https://aka.doubaocdn.com/s/4uhc9d37NY',   /* v5.1 kernel（2026-12-10 数据，hash 57912c7003d4） */
  'https://aka.doubaocdn.com/s/SIkTF2uv2Z',   /* v5.1 离线全量包 */
  'https://aka.doubaocdn.com/s/5PEpkwgZUA',   /* v5.1 首版 kernel（2026-12-09 数据） */
  'https://aka.doubaocdn.com/s/ZDeVLJMJ0w',   /* v5.1 首版离线全量包 */
  'https://aka.doubaocdn.com/s/xrsVzD56PU',   /* v4.1 内置核心包（2026-12-09 数据） */
  'https://aka.doubaocdn.com/s/Nbybh2LLgq',   /* v4.1 内置离线全量包 */
  'https://aka.doubaocdn.com/s/xAVxUlsnim',   /* v3.8 内置核心包（2026-12-08 数据） */
  'https://aka.doubaocdn.com/s/XSti3Y28Lx',   /* v3.8 内置离线全量包 */
  'https://aka.doubaocdn.com/s/S1UxptfrBH',
  'https://aka.doubaocdn.com/s/O9X449bV3M',
  'https://aka.doubaocdn.com/s/rAF4wQt5jU',
  'https://aka.doubaocdn.com/s/oEGOczs58Y',
  'https://aka.doubaocdn.com/s/bgWhfKWYm5',
  'https://aka.doubaocdn.com/s/dK6RSYpOAY',
  'https://aka.doubaocdn.com/s/DaHNbmhT6g',
];
function appVersion() {
  try {
    if (window.Native && Native.version) {
      const v = Native.version();
      if (v) return v;
    }
  } catch (e) { /* 忽略 */ }
  return APP_VERSION;
}

/* ------------------------------------------------------------ 工具 */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'html') el.innerHTML = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k === 'data') for (const [dk, dv] of Object.entries(v)) el.dataset[dk] = dv;
      else el.setAttribute(k, v === true ? '' : v);
    }
  }
  append(el, kids);
  return el;
}
function append(el, kids) {
  for (const k of kids.flat(3)) {
    if (k == null || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function num(v, digits = 2) {
  if (v == null || v === '' || isNaN(Number(v))) return '—';
  const n = Number(v);
  return n.toLocaleString('zh-CN', { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}
/* 固定小数位（不带则补 0）：目标价、EPS 这类需要「35.60」而不是「35.6」 */
function fixed(v, digits = 2) {
  if (v == null || v === '' || isNaN(Number(v))) return '—';
  return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
function pct(v, digits = 1) {
  if (v == null || isNaN(Number(v))) return '—';
  return (Number(v) * 100).toFixed(digits) + '%';
}
function shortDate(s) {
  if (!s) return '';
  const m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${m[2]}-${m[3]}` : String(s);
}
function fullDate(s) {
  if (!s) return '—';
  const m = String(s).match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${m[1]}年${Number(m[2])}月${Number(m[3])}日` : String(s);
}
/* 时间口径（v6.2）：库内一律存带 Z 的 ISO 8601 UTC；展示统一按 Asia/Shanghai。
   v6.1 及以前 nowStr() 存的是「去掉 Z 的 UTC 字符串」，readTs 对它按 UTC 解释，
   所以历史数据不会因为这次改动整体偏移 8 小时。交易日 / 报告发布日期仍是 date-only 字段。 */
const TZ = 'Asia/Shanghai';
const DT_DATE = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' });
const DT_TIME = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: false });
function readTs(s) {
  if (s == null || s === '') return NaN;
  if (typeof s === 'number') return s;
  const t = String(s).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return Date.parse(t + 'T00:00:00+08:00');          /* 纯日期按北京日界 */
  if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?(\.\d+)?$/.test(t)) {
    return Date.parse(t.replace(' ', 'T') + 'Z');                                       /* 老记录：无时区按 UTC */
  }
  return Date.parse(t);
}
function dateTime(s) {
  if (s == null || s === '') return '—';
  const raw = String(s).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;      /* 纯日期（交易日 / 报告日）不补 00:00 */
  const t = readTs(raw);
  if (!t) return '—';
  const d = new Date(t);
  return DT_DATE.format(d) + ' ' + DT_TIME.format(d);
}
function todayStr() { return DT_DATE.format(new Date()); }
function uid(prefix = 'x') {
  return `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}
function hl(text, kw) {
  const t = String(text ?? '');
  if (!kw) return esc(t);
  const i = t.toLowerCase().indexOf(kw.toLowerCase());
  if (i < 0) return esc(t);
  return esc(t.slice(0, i)) + '<mark>' + esc(t.slice(i, i + kw.length)) + '</mark>' + esc(t.slice(i + kw.length));
}
/* 列表行允许的少量内联标记（列高亮 / 代码标签）。其余标签一律降级为纯文本，
   属性只保留 class —— 导入包或外部资料里的 <img onerror> / <script> 到不了 DOM。 */
const SAFE_INLINE = new Set(['SPAN', 'MARK', 'I', 'B', 'EM', 'STRONG', 'BR', 'SMALL']);
function sanitizeHtml(v) {
  const s = String(v ?? '');
  if (s.indexOf('<') < 0) return s;
  const tpl = document.createElement('template');
  tpl.innerHTML = s;
  const walk = (node) => {
    for (const child of Array.prototype.slice.call(node.childNodes)) {
      if (child.nodeType !== 1) continue;
      if (!SAFE_INLINE.has(child.tagName)) {
        child.replaceWith(document.createTextNode(child.textContent || ''));
        continue;
      }
      for (const a of Array.prototype.slice.call(child.attributes)) {
        if (a.name !== 'class') child.removeAttribute(a.name);
      }
      walk(child);
    }
  };
  walk(tpl.content);
  return tpl.innerHTML;
}
function splitList(s) {
  return String(s || '').split(/[,，、;；\s]+/).map((x) => x.trim()).filter(Boolean);
}

/* ------------------------------------------------------------ 图标 */
const I = {
  concepts: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a3 3 0 0 0-3 3v1H7a3 3 0 0 0 0 6h2v1a3 3 0 0 0 6 0v-1h2a3 3 0 0 0 0-6h-2V6a3 3 0 0 0-3-3z"/><circle cx="12" cy="12" r="1.6"/></svg>',
  stocks: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19h16"/><path d="M5 15l4-4 3 3 6-7"/><path d="M15 7h3v3"/></svg>',
  timeline: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h10M4 12h16M4 18h7"/><circle cx="18" cy="6" r="1.4"/><circle cx="15" cy="18" r="1.4"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
  settings: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3h.1a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8v.1a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/></svg>',
  /* 机会（v9.6）：靶心十字线，线性描边与其余五个 tab 一致 */
  rec: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.2"/><path d="M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3"/></svg>',
  plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
  chev: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg>',
  back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg>',
  x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L19 9a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M14.5 7.5l2 2"/></svg>',
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
  link: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg>',
  refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 1 0 2 5.5"/><path d="M20 5v6h-6"/></svg>',
  download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></svg>',
  upload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V5M7 9l5-5 5 5M5 20h14"/></svg>',
  doc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M10 12h5M10 16h5"/></svg>',
  flag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V4M5 5h11l-2 3.5 2 3.5H5"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>',
  info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/></svg>',
  warn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17h.01"/></svg>',
  chain: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M8.5 6H14a4 4 0 0 1 0 8h-4a4 4 0 0 0 0 8h5.5"/></svg>',
  tag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="7.5" r="1.2"/></svg>',
  box: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8l8-4 8 4v8l-8 4-8-4z"/><path d="M4 8l8 4 8-4M12 12v8"/></svg>',
  bank: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 9.5L12 4l9 5.5"/><path d="M5 10v8M19 10v8M3 20h18"/><path d="M8.5 13.5v4M12 13.5v4M15.5 13.5v4"/></svg>',
  empty: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5" width="17" height="14" rx="3"/><path d="M8 10h8M8 14h5"/></svg>',
  star: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4l2.4 5 5.6.7-4 4 1 5.6-5-2.7-5 2.7 1-5.6-4-4 5.6-.7z"/></svg>',
};
const icon = (name, cls = '') => h('span', { class: `ico ${cls}`, html: I[name] || '' });

/* ------------------------------------------------------------ 存储（IndexedDB） */
/* localStorage 回退通道只能存字符串：gzip 字节必须显式包装成 base64，
   否则 JSON.stringify(Uint8Array) 会变成 {"0":31,"1":139,...}，读回来 toBytes() 认不出。 */
const BYTES_TAG = '__sdb_bytes__';
function b64Encode(u8) {
  let s = '';
  const CH = 0x8000;
  for (let i = 0; i < u8.length; i += CH) s += String.fromCharCode.apply(null, u8.subarray(i, i + CH));
  return btoa(s);
}
function b64Decode(str) {
  const bin = atob(str);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
const Store = {
  db: null,
  async init() {
    try {
      this.db = await new Promise((res, rej) => {
        const r = indexedDB.open('stockdb', 1);
        r.onupgradeneeded = () => r.result.createObjectStore('kv');
        r.onsuccess = () => res(r.result);
        r.onerror = () => rej(r.error);
      });
    } catch (e) { this.db = null; }
  },
  async get(k) {
    if (!this.db) {
      try {
        const v = JSON.parse(localStorage.getItem('sdb_' + k) || 'null');
        if (v && typeof v === 'object' && v[BYTES_TAG]) return b64Decode(String(v.b64 || ''));
        return v;
      } catch (e) { return null; }
    }
    return new Promise((res) => {
      const t = this.db.transaction('kv', 'readonly').objectStore('kv').get(k);
      t.onsuccess = () => res(t.result ?? null);
      t.onerror = () => res(null);
    });
  },
  async set(k, v) {
    let bytes = null;
    if (v instanceof Uint8Array) bytes = v;
    else if (typeof ArrayBuffer === 'function' && v instanceof ArrayBuffer) bytes = new Uint8Array(v);
    if (!this.db) {
      try {
        const val = bytes ? { [BYTES_TAG]: 1, b64: b64Encode(bytes) } : v;
        localStorage.setItem('sdb_' + k, JSON.stringify(val));
      } catch (e) { return false; }
      return true;
    }
    return new Promise((res) => {
      try {
        const tx = this.db.transaction('kv', 'readwrite');
        tx.oncomplete = () => res(true);
        tx.onerror = () => res(false);
        tx.onabort = () => res(false);
        tx.objectStore('kv').put(bytes || v, k);
      } catch (e) { res(false); }
    });
  },
  /** 同一个 readwrite 事务里写多条（版本指针 previous + active 必须同生共死，复核第 1 项） */
  async setMany(pairs) {
    if (!this.db) {
      let ok = true;
      for (const [k, v] of pairs) { if (!(await this.set(k, v))) ok = false; }
      return ok;
    }
    return new Promise((res) => {
      try {
        const tx = this.db.transaction('kv', 'readwrite');
        tx.oncomplete = () => res(true);
        tx.onerror = () => res(false);
        tx.onabort = () => res(false);
        const os = tx.objectStore('kv');
        for (const [k, v] of pairs) os.put(v, k);
      } catch (e) { res(false); }
    });
  },
  /** 按键前缀列出已有键（清理分片缓存用） */
  async keys(prefix) {
    if (!this.db) {
      const out = [];
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const k = localStorage.key(i);
          if (k && k.indexOf('sdb_' + prefix) === 0) out.push(k.slice(4));
        }
      } catch (e) { /* ignore */ }
      return out;
    }
    return new Promise((res) => {
      const out = [];
      try {
        const req = this.db.transaction('kv', 'readonly').objectStore('kv').getAllKeys();
        req.onsuccess = () => {
          for (const k of req.result || []) if (String(k).indexOf(prefix) === 0) out.push(String(k));
          res(out);
        };
        req.onerror = () => res(out);
      } catch (e) { res(out); }
    });
  },
  async del(k) {
    if (!this.db) { try { localStorage.removeItem('sdb_' + k); } catch (e) { return false; } return true; }
    return new Promise((res) => {
      try {
        const tx = this.db.transaction('kv', 'readwrite');
        tx.oncomplete = () => res(true);
        tx.onerror = () => res(false);
        tx.onabort = () => res(false);
        tx.objectStore('kv').delete(k);
      } catch (e) { res(false); }
    });
  },
};

/* ------------------------------------------------------------ 压缩存储（v7）
   真机基线：旧格式把整个 4.5MB 核心包当 JSON 对象塞进 IndexedDB，启动时整体反序列化，
   首屏必然慢一拍；47 个分片又是另一份 23MB。v7 改成：
     k7 / d7 / shard7:<sid> 三个前缀，值一律是 gzip 后的 Uint8Array（内核不支持时退回原始 JSON 字节）；
     启动只解 kernel → 立刻首屏，docs（资料正文 2.4MB）用 requestIdleCallback 空闲再解；
     分片一律全量落盘（v9.2 起不再有开关、不再淘汰），打开任意概念都不再请求网络。
   Chrome 129+ 自己会对大 IDB value 做 Snappy，所以最终收益必须量 usage，不能按离线包体积推算。 */
const V7 = {
  K: 'k7', D: 'd7', LRU: 'lru7',
  S: (sid, rid) => 'shard8:' + String(rid || activeRid() || 'none') + ':' + sid,
  LEGACY: ['snapshot', 'shard:', 'shard7:'],
};
/* v9.14 版本化存储（复核第 1 项）：
     bundle:<release_id>:kernel / bundle:<release_id>:docs  每个版本独立命名空间
     bundle:active / bundle:previous                        生效指针与上一版指针（同一事务切换）
     shard8:<release_id>:<sid>                              分片缓存绑定 release_id，不串版（复核第 11 项）
   旧键 k7 / d7 / shard7:* 只用于首次启动迁移，之后不再写。 */
const BUNDLE_PRE = 'bundle:';
const BUNDLE_ACTIVE = 'bundle:active';
const BUNDLE_PREV = 'bundle:previous';
const kernelKeyFor = (rid) => BUNDLE_PRE + String(rid) + ':kernel';
const docsKeyFor = (rid) => BUNDLE_PRE + String(rid) + ':docs';
let ACTIVE_RID = '';
function activeRid() {
  if (ACTIVE_RID) return ACTIVE_RID;
  try {
    if (typeof DB !== 'undefined' && DB && DB.meta && DB.meta.hash) return String(DB.meta.hash);
  } catch (e) { /* ignore */ }
  return '';
}
const canGz = typeof CompressionStream === 'function';
const canUnGz = typeof DecompressionStream === 'function';

async function gzipBytes(text) {
  if (!canGz) return new TextEncoder().encode(text);
  const stream = new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}
function isGzBytes(b) {
  return !!b && b.length >= 2 && b[0] === 0x1f && b[1] === 0x8b;
}
async function gunzipText(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (!isGzBytes(u8)) return new TextDecoder('utf-8').decode(u8);
  if (!canUnGz) throw new Error('当前内核不支持 gzip 解压');
  const stream = new Blob([u8]).stream().pipeThrough(new DecompressionStream('gzip'));
  return await new Response(stream).text();
}
async function toBytes(v) {
  if (v == null) return null;
  if (v instanceof Uint8Array) return v;
  if (v instanceof ArrayBuffer) return new Uint8Array(v);
  if (typeof Blob === 'function' && v instanceof Blob) return new Uint8Array(await v.arrayBuffer());
  if (ArrayBuffer.isView(v)) return new Uint8Array(v.buffer, v.byteOffset, v.byteLength);
  return null;                       /* 旧格式的 JSON 对象：交给调用方按对象处理 */
}
async function saveJsonGz(key, obj) {
  const text = JSON.stringify(obj);
  /* 回退通道（无 IndexedDB）只有 5MB 额度：不往里塞整包，写不下就明确失败，不假装成功 */
  if (!Store.db) {
    if (text.length > 1_500_000) return false;
    return Store.set(key, obj);
  }
  try { return await Store.set(key, await gzipBytes(text)); }
  catch (e) { return Store.set(key, obj); }   /* 压缩失败也不能丢数据 */
}
async function loadJsonGz(key) {
  const raw = await Store.get(key);
  if (raw == null) return null;
  const bytes = await toBytes(raw);
  if (!bytes) return raw;                     /* 旧对象直存：原样返回 */
  try { return JSON.parse(await gunzipText(bytes)); }
  catch (e) { return null; }
}

/* ------------------------------------------------------------ SHA-256（v9.14，复核第 2 项）
   优先用内核 WebCrypto；不可用时用下面的纯 JS 实现兜底，保证任何 WebView 上校验都真的执行，
   而不是「算不出来就跳过校验」。输入统一为明文字节的 SHA-256，输出 64 位小写 hex。 */
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);
function sha256BytesSync(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const len = u8.length;
  const padLen = ((len + 9 + 63) >> 6) << 6;
  const buf = new Uint8Array(padLen);
  buf.set(u8);
  buf[len] = 0x80;
  const dv = new DataView(buf.buffer);
  const bitsHi = Math.floor((len * 8) / 4294967296);
  const bitsLo = (len * 8) >>> 0;
  dv.setUint32(padLen - 8, bitsHi);
  dv.setUint32(padLen - 4, bitsLo);
  const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const w = new Uint32Array(64);
  const rotr = (x, n) => (x >>> n) | (x << (32 - n));
  for (let off = 0; off < padLen; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] = (h[0] + a) >>> 0; h[1] = (h[1] + b) >>> 0; h[2] = (h[2] + c) >>> 0; h[3] = (h[3] + d) >>> 0;
    h[4] = (h[4] + e) >>> 0; h[5] = (h[5] + f) >>> 0; h[6] = (h[6] + g) >>> 0; h[7] = (h[7] + hh) >>> 0;
  }
  let out = '';
  for (let i = 0; i < 8; i++) out += h[i].toString(16).padStart(8, '0');
  return out;
}
async function sha256Hex(data) {
  const bytes = typeof data === 'string'
    ? new TextEncoder().encode(data)
    : (data instanceof Uint8Array ? data : new Uint8Array(data));
  if (typeof crypto !== 'undefined' && crypto.subtle && crypto.subtle.digest) {
    try {
      const d = await crypto.subtle.digest('SHA-256', bytes);
      return [...new Uint8Array(d)].map((x) => x.toString(16).padStart(2, '0')).join('');
    } catch (e) { /* 非安全上下文等：走纯 JS 兜底 */ }
  }
  return sha256BytesSync(bytes);
}
async function verifySha256(label, textOrBytes, want) {
  const w = String(want || '').trim().toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(w)) throw new Error(`${label}缺少有效的 sha256 校验值，拒绝写入`);
  const got = await sha256Hex(textOrBytes);
  if (got !== w) throw new Error(`${label} sha256 校验失败（收到 ${got.slice(0, 12)}… ≠ 应为 ${w.slice(0, 12)}…）`);
  return true;
}

/* 分片访问顺序（v9.2）：只记最近用过的顺序，供启动预热挑「最近 3 个」先载入内存；
   落盘一律全量、不再按用量淘汰，所以这里不删任何缓存键。 */
async function lruTouch(sid) {
  let list = (await Store.get(V7.LRU)) || [];
  if (!Array.isArray(list)) list = [];
  list = [sid, ...list.filter((x) => x !== sid)].slice(0, 8);
  await Store.set(V7.LRU, list);
  Shards.cached = await countShardCache();
  return list;
}
async function lruList() {
  const list = await Store.get(V7.LRU);
  return Array.isArray(list) ? list : [];
}
/* 后台把还没落盘的分片全部补齐：3 并发、单片失败重试一次，不阻塞首屏 */
async function cacheAllShards(opts = {}) {
  const quiet = !!(opts && opts.quiet);
  if (ShardPrefetch.running) return;
  const sids = Object.keys(DB.shards || {});
  if (!sids.length) return;
  ShardPrefetch.running = true;
  ShardPrefetch.total = sids.length;
  ShardPrefetch.done = 0;
  ShardPrefetch.failed = 0;
  let idx = 0;
  const worker = async () => {
    while (idx < sids.length) {
      const sid = sids[idx++];
      const meta = DB.shards[sid];
      const cids = (meta && meta.cids) || [];
      if (!cids.length) { ShardPrefetch.done += 1; continue; }
      try {
        if (!(await loadShardCache(sid))) {
          const text = await httpText(meta.url, { timeoutMs: 15000, tries: 2 });
          await verifySha256(`分片 ${sid} `, text, meta.sha256);
          const payload = JSON.parse(text);
          mergeShard(payload, { defer: true });
          if (!(await persistShardCache(sid, payload))) throw new Error('分片本地缓存写入失败');
        }
      } catch (e) {
        ShardPrefetch.failed += 1;
      }
      ShardPrefetch.done += 1;
      Shards.cached = await countShardCache();
    }
  };
  try {
    await Promise.all([worker(), worker(), worker()]);
  } finally {
    ShardPrefetch.running = false;
    buildIndexes();
    if (!quiet) toast(ShardPrefetch.failed
      ? `板块理由已缓存 ${ShardPrefetch.done - ShardPrefetch.failed} / ${ShardPrefetch.total} 片（${ShardPrefetch.failed} 片失败，下次启动重试）`
      : `板块理由已全部缓存到本机（${ShardPrefetch.total} 片）`);
    renderSafe();
  }
}

/* ------------------------------------------------------------ 数据与索引 */
let DB = null;
const IX = {};

function emptySnap() {
  return {
    meta: { schema: 7, generated_at: '', counts: {}, hash: '', docs_url: '' },
    stocks: [], concepts: [], links: [], link_history: [], concept_relations: [],
    industries: [], stock_industries: [], chain: [], business: [], financials: [], metrics: [],
    notes: [], note_stocks: [], note_concepts: [], events: [], event_stocks: [], event_concepts: [],
    reports: [], report_stocks: [], report_concepts: [],
    report_forecasts: [], report_revisions: [], views: [], stock_relations: [],
    sources: [], tags: [], entity_tags: [], ai_analyses: [], batches: [], changelog: [], conflicts: [],
    ths_index: [], shards: {},
    /* 资料原文摘录（数据侧新增；缺字段时按空数组处理） */
    excerpts: [], excerpt_stocks: [], excerpt_concepts: [], excerpt_covers: [],
    /* 时效条目（v6.1：避雷针的解禁 / 风险监控 / 严重异动）；老包没有这个字段，按空数组 */
    alerts: [],
    /* 行情快照 + 龙虎榜（v6.2，随资料包下发；老包没有，按空处理） */
    market: null,
  };
}

function setData(snap) {
  const s = { ...emptySnap(), ...snap };
  DB = {
    meta: s.meta || {},
    stocks: new Map(decodeStocks(s.stocks).map((x) => [x.code, x])),
    concepts: new Map((s.concepts || []).map((x) => [x.id, x])),
    links: s.links || [],
    linkHistory: s.link_history || [],
    conceptRelations: s.concept_relations || [],
    industries: new Map((s.industries || []).map((x) => [x.id, x])),
    stockIndustries: s.stock_industries || [],
    chain: s.chain || [],
    business: s.business || [],
    financials: s.financials || [],
    metrics: s.metrics || [],
    notes: new Map((s.notes || []).map((x) => [x.id, x])),
    events: new Map((s.events || []).map((x) => [x.id, x])),
    /* 研报 id 统一成字符串：包内是数字 id、本地新增是 rep_xxx，两种都能按同一把键更新 */
    reports: new Map((s.reports || []).filter((x) => x && x.id != null)
      .map((x) => [String(x.id), { ...x, id: String(x.id) }])),
    report_stocks: (s.report_stocks || []).map((r) => ({
      rid: String(r.rid), code: r.code, role: r.role || 'primary', evidence: r.evidence || null,
    })),
    report_concepts: (s.report_concepts || []).map((r) => ({
      rid: String(r.rid), cid: r.cid, role: r.role || 'primary',
      evidence: r.evidence || null, locator: r.locator || null,
      matched_term: r.matched_term || null, confidence: r.confidence,
      review_status: r.review_status || null })),
    reportForecasts: s.report_forecasts || [],
    reportRevisions: s.report_revisions || [],
    views: s.views || [],
    relations: s.stock_relations || [],
    sources: new Map((s.sources || []).map((x) => [x.id, x])),
    tags: new Map((s.tags || []).map((x) => [x.id, x])),
    entityTags: s.entity_tags || [],
    ai: s.ai_analyses || [],
    batches: s.batches || [],
    changelog: s.changelog || [],
    conflicts: s.conflicts || [],
    excerptCovers: s.excerpt_covers || [],
    alerts: s.alerts || [],
    thsIndex: s.ths_index || [],
    shards: s.shards || {},
    market: DB ? DB.market : null,      /* 行情不随 kernel 走，mergeDocs 负责填 */
    rec: null,                          /* 机会推荐（v9.6）：只随 docs 走，老包为 null → 空态 */
    bankDiv: null,                      /* 银行股息分析（v9.12）：只随 docs 走，老包为 null → 入口卡置灰 */
  };
  if (DB) DB.bankDiv = DB.bankDiv || null;
  buildIndexes();
}

function buildIndexes() {
  const m = (k, v) => { if (!IX[k]) IX[k] = new Map(); if (!IX[k].has(v)) IX[k].set(v, []); return IX[k].get(v); };
  for (const k of Object.keys(IX)) delete IX[k];
  IX.linksByCode = new Map(); IX.linksByCid = new Map();
  IX.noteByCode = new Map(); IX.noteByCid = new Map();
  IX.eventByCode = new Map(); IX.eventByCid = new Map();
  IX.reportByCode = new Map(); IX.reportByCid = new Map();
  /* 研报↔股票/概念/预测 按 rid 的反向索引（v9.5）：详情页不再对整表做线性 filter */
  IX.repCodesByRid = new Map(); IX.repCidsByRid = new Map();
  IX.repForecastByRid = new Map(); IX.repRoleByKey = new Map();
  IX.finByCode = new Map(); IX.metByCode = new Map(); IX.bizByCode = new Map();
  IX.viewByCode = new Map(); IX.viewByCid = new Map();
  IX.relByCode = new Map(); IX.chainByNode = new Map();
  IX.tagsByEntity = new Map(); IX.tagsOf = new Map();
  IX.indByCode = new Map(); IX.crelByCid = new Map();
  IX.thsByCid = new Map(); IX.thsByCode = new Map();

  const put = (map, key, val) => { if (key == null) return; if (!map.has(key)) map.set(key, []); map.get(key).push(val); };

  for (const l of DB.links) {
    put(IX.linksByCode, l.code, l); put(IX.linksByCid, l.cid, l);
  }
  for (const r of DB.note_stocks || []) put(IX.noteByCode, r.code, r.nid);
  for (const r of DB.note_concepts || []) put(IX.noteByCid, r.cid, r.nid);
  for (const r of DB.event_stocks || []) put(IX.eventByCode, r.code, r.eid);
  for (const r of DB.event_concepts || []) put(IX.eventByCid, r.cid, r.eid);
  for (const r of DB.report_stocks || []) {
    put(IX.reportByCode, r.code, r.rid);
    put(IX.repCodesByRid, String(r.rid), r.code);
    IX.repRoleByKey.set(String(r.rid) + '|' + r.code, r.role || 'primary');
  }
  for (const r of DB.report_concepts || []) {
    put(IX.reportByCid, r.cid, r.rid);
    put(IX.repCidsByRid, String(r.rid), r.cid);
  }
  for (const f of DB.reportForecasts || []) put(IX.repForecastByRid, String(f.rid), f);
  for (const f of DB.financials) put(IX.finByCode, f.code, f);
  for (const x of DB.metrics) put(IX.metByCode, x.code, x);
  for (const b of DB.business) put(IX.bizByCode, b.code, b);
  for (const v of DB.views) { put(IX.viewByCode, v.code, v); put(IX.viewByCid, v.cid, v); }
  for (const r of DB.relations) { put(IX.relByCode, r.code_a, r); put(IX.relByCode, r.code_b, r); }
  for (const c of DB.chain) {
    put(IX.chainByNode, `${c.up_type}:${c.up_id}`, { ...c, dir: 'up' });
    put(IX.chainByNode, `${c.down_type}:${c.down_id}`, { ...c, dir: 'down' });
  }
  for (const si of DB.stockIndustries) put(IX.indByCode, si.code, si);
  for (const cr of DB.conceptRelations) { put(IX.crelByCid, cr.cid_a, cr); put(IX.crelByCid, cr.cid_b, cr); }
  for (const t of DB.entityTags) {
    const tag = DB.tags.get(t.tag_id);
    if (!tag) continue;
    put(IX.tagsByEntity, `${t.entity_type}:${t.entity_id}`, tag.name);
    put(IX.tagsOf, tag.name, `${t.entity_type}:${t.entity_id}`);
  }
  /* 同花顺概念索引：概念 → {n, shard, core}；股票 → 概念 id。
     v7 起 kernel 不再存 ths_index.codes（那是分片 links 的完整复制，纯重复约 700KB），
     所以「股票 → 概念」的内置索引只覆盖 core（龙头股），其余靠已载入的分片补充。 */
  for (const e of DB.thsIndex) {
    if (!e || e.cid == null) continue;
    IX.thsByCid.set(e.cid, e);
    for (const code of e.core || []) put(IX.thsByCode, code, e.cid);
  }
  /* 趋势核心（v9.2）：概念 → [{code,rank,gain,p0,p1}]；股票 → [{cid,rank,gain}] */
  IX.trendByCid = new Map(); IX.coreByCode = new Map();
  for (const e of DB.thsIndex) {
    if (!e || e.cid == null || !Array.isArray(e.trend) || !e.trend.length) continue;
    const rows = e.trend.map((t) => ({ code: t[0], rank: t[1], gain: t[2], p0: t[3], p1: t[4] }));
    IX.trendByCid.set(e.cid, rows);
    for (const r of rows) put(IX.coreByCode, r.code, { cid: e.cid, rank: r.rank, gain: r.gain });
  }
  IX.mktByBase = null;
  /* 冲突覆盖索引：摘录行据此显示「已由 …更新」（数据变更后重建，避免缓存旧标记） */
  if (typeof rebuildCoverIndex === 'function') rebuildCoverIndex(DB.excerptCovers);
}

/* 多对多表需要从快照保存，setData 里补存。
   注意：report_stocks / report_concepts 用 setData 里已归一化的版本（rid 统一成字符串），
   这里重写会被原始快照覆盖回去，所以这两张表不再在这里赋值。 */
const _origSetData = setData;
setData = function (snap) {
  _origSetData(snap);
  DB.note_stocks = snap.note_stocks || [];
  DB.note_concepts = snap.note_concepts || [];
  DB.event_stocks = snap.event_stocks || [];
  DB.event_concepts = snap.event_concepts || [];
  /* 资料原文摘录：原始数组留在 DB 里备查，索引与查询交给 EXC（excerpts-data.js） */
  DB.excerpts = snap.excerpts || [];
  DB.excerpt_stocks = snap.excerpt_stocks || [];
  DB.excerpt_concepts = snap.excerpt_concepts || [];
  if (typeof EXC !== 'undefined') { try { EXC.load(snap); } catch (e) { /* 摘录索引失败不影响主数据 */ } }
  buildIndexes();
};

/* 股票在包里按列存（5585 行 × 13 个字段名，对象数组光键名就 490KB），这里还原成对象 */
function decodeStocks(v) {
  if (!v) return [];
  if (Array.isArray(v)) return v;
  const cols = v.cols, rows = v.rows;
  if (!Array.isArray(cols) || !Array.isArray(rows)) return [];
  const out = new Array(rows.length);
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i], o = {};
    for (let c = 0; c < cols.length; c++) if (r[c] != null) o[cols[c]] = r[c];
    out[i] = o;
  }
  return out;
}

/* 资料正文包（docs.json）：启动时不在首屏关键路径上，空闲再并进来 */
function mergeDocs(docs) {
  if (!docs) return false;
  /* 时效：过期的资料 / 条目在入内存前就拦掉——同一份包再导入一次也不会「复活」 */
  const allNotes = docs.notes || [];
  const liveNotes = allNotes.filter((x) => !isStale(x));
  const deadNids = new Set(allNotes.filter((x) => isStale(x)).map((x) => x.id));
  const allX = docs.excerpts || [];
  const liveX = allX.filter((x) => !deadNids.has(x.nid));
  const deadX = new Set(allX.filter((x) => deadNids.has(x.nid)).map((x) => String(x.id)));
  const allAlerts = docs.alerts || [];
  const liveA = allAlerts.filter((a) => !isStale(a));
  TTL.dropped = deadNids.size + (allAlerts.length - liveA.length);
  DB.notes = new Map(liveNotes.map((x) => [x.id, x]));
  DB.alerts = liveA;
  DB.note_stocks = (docs.note_stocks || []).filter((r) => !deadNids.has(r.nid));
  DB.note_concepts = (docs.note_concepts || []).filter((r) => !deadNids.has(r.nid));
  DB.excerpts = liveX;
  DB.excerpt_stocks = (docs.excerpt_stocks || []).filter((r) => !deadX.has(String(r.xid)));
  DB.excerpt_concepts = (docs.excerpt_concepts || []).filter((r) => !deadX.has(String(r.xid)));
  DB.excerptCovers = docs.excerpt_covers || [];
  /* 研报（v6.2）：整体替换 —— 包内没有的那篇就是「库里已删」，本地随之消失，不留空壳；
     withdrawn 的保留记录（详情标「已撤回」），默认列表过滤掉。 */
  if (Array.isArray(docs.reports)) {
    DB.reports = new Map(docs.reports
      .filter((r) => r && r.id != null && (r.status || 'active') !== 'deleted')
      .map((r) => [String(r.id), { ...r, id: String(r.id) }]));
    DB.report_stocks = (docs.report_stocks || []).map((r) => ({
      rid: String(r.rid), code: r.code, role: r.role || 'primary', evidence: r.evidence || null,
    }));
    DB.report_concepts = (docs.report_concepts || []).map((r) => ({
      rid: String(r.rid), cid: r.cid, role: r.role || 'primary',
      evidence: r.evidence || null, locator: r.locator || null,
      matched_term: r.matched_term || null, confidence: r.confidence,
      review_status: r.review_status || null,
    }));
    DB.reportForecasts = docs.report_forecasts || [];
    DB.reportRevisions = docs.report_revisions || [];
  }
  /* 行情：包里没有就保持上一次的（避免一次坏包把当日行情抹掉） */
  if (docs.market) mergeMarket(docs.market);
  /* 机会推荐（v9.6）：整包替换；包里没有 rec 键（老包）→ null，页面走空态不报错 */
  DB.rec = normalizeRec(docs.rec);
  /* 银行股息分析（v9.12）：整包替换；包里没有这一段（老包）就保持上一次的，不清空已有数据 */
  if (docs.bank_div && Array.isArray(docs.bank_div.banks)) DB.bankDiv = docs.bank_div;
  const exc = {
    notes: liveNotes, note_stocks: DB.note_stocks, note_concepts: DB.note_concepts,
    excerpts: liveX, excerpt_stocks: DB.excerpt_stocks,
    excerpt_concepts: DB.excerpt_concepts,
  };
  if (typeof EXC !== 'undefined') { try { EXC.load(exc); } catch (e) { /* ignore */ } }
  buildIndexes();
  /* 本地编辑必须排在资料包之后回放：docs 会整体替换 notes / reports，先回放等于白写 */
  replayLocalOps();
  Docs.loaded = true;
  return true;
}
/* ------------------------------------------------------------ 行情快照（v6.2）
   包内是列式：{quote_dates:[], quote:{codes:[], rows:[[di,ci,o,h,l,c,vol,amt,turn,pct,pe,dy,tmv,fmv]]}}。
   这里还原成「按代码分组、按日期升序」的结构，个股页取最后一条即当日行情。
   缺值一律 null，展示层统一显示「—」，绝不把 0 当缺失。 */
function mergeMarket(raw) {
  if (!raw || typeof raw !== 'object') { DB.market = null; return; }
  const M = {
    raw,
    quoteDates: raw.quote_dates || [],
    quoteByCode: new Map(),
    indexDates: raw.index_dates || [],
    indexLatest: new Map(),
    indexList: [],
    lhb: Array.isArray(raw.lhb) ? raw.lhb : [],
    lhbByCode: new Map(),
    dividendByCode: new Map(),
    dividendPolicy: (raw.dividend && raw.dividend.policy) || '',
    meta: raw.meta || {},
  };
  const dv = raw.dividend;
  if (dv && Array.isArray(dv.codes)) {
    dv.codes.forEach((c, i) => {
      M.dividendByCode.set(c, {
        y: dv.yield_pct ? dv.yield_pct[i] : null,
        st: dv.data_status ? dv.data_status[i] : '',
        n: dv.n_events ? dv.n_events[i] : null,
      });
    });
  }
  const q = raw.quote || {};
  const codes = q.codes || [];
  for (const r of q.rows || []) {
    const code = codes[r[1]];
    if (!code) continue;
    const rec = {
      date: M.quoteDates[r[0]], open: r[2], high: r[3], low: r[4], close: r[5],
      volume: r[6], amount: r[7], turnover: r[8], pct: r[9], pe: r[10], dy: r[11],
      tmv: r[12] == null ? null : r[12], fmv: r[13] == null ? null : r[13],
    };
    let arr = M.quoteByCode.get(code);
    if (!arr) { arr = []; M.quoteByCode.set(code, arr); }
    arr.push(rec);
  }
  const ix = raw.index || {};
  const icodes = ix.codes || [];
  const inames = ix.names || [];
  for (const r of ix.rows || []) {
    const code = icodes[r[1]];
    if (!code) continue;
    const rec = {
      date: M.indexDates[r[0]], code, name: inames[r[1]] || code,
      open: r[2], high: r[3], low: r[4], close: r[5], volume: r[6], amount: r[7], pct: r[8],
    };
    const cur = M.indexLatest.get(code);
    if (!cur || String(rec.date) >= String(cur.date)) M.indexLatest.set(code, rec);
  }
  M.indexList = icodes.map((c) => M.indexLatest.get(c)).filter(Boolean);
  for (const x of M.lhb) {
    if (!x || !x.code) continue;
    let arr = M.lhbByCode.get(x.code);
    if (!arr) { arr = []; M.lhbByCode.set(x.code, arr); }
    arr.push(x);
  }
  DB.market = M;
}
/* 元 → 「N.NN 亿」；null 显示「—」，不把 0 当缺失 */
function yiText(v) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!isFinite(n)) return '—';
  return (n / 1e8).toFixed(2) + ' 亿';   /* 固定两位小数、不加千分位 */
}
const marketQuote = (code) => {
  const m = DB.market;
  if (!m) return null;
  const arr = m.quoteByCode.get(code);
  return arr && arr.length ? arr[arr.length - 1] : null;
};
const marketPrevQuote = (code) => {
  const m = DB.market;
  if (!m) return null;
  const arr = m.quoteByCode.get(code);
  return arr && arr.length > 1 ? arr[arr.length - 2] : null;
};
const lhbOfCode = (code) => (DB.market && DB.market.lhbByCode.get(code)) || [];
/* 股息率（v9.8）：独立自算 TTM，只展示、不进评分；缺失返回 null，不用 0 冒充 */
const marketDividend = (code) => (DB.market && DB.market.dividendByCode.get(code)) || null;

/* 涨跌展示：null 显示「—」；正红负绿（与 A 股习惯一致） */
function pctText(v, digits = 2) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!isFinite(n)) return '—';
  return (n > 0 ? '+' : '') + n.toFixed(digits) + '%';
}
function pctEl(v, digits = 2) {
  if (v == null || v === '') return h('span', { class: 'flat' }, '—');
  const n = Number(v);
  if (!isFinite(n)) return h('span', { class: 'flat' }, '—');
  return h('span', { class: n > 0 ? 'up' : n < 0 ? 'down' : 'flat' }, pctText(n, digits));
}
/* 金额：元 → 亿/万 */
function moneyText(v) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!isFinite(n)) return '—';
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + ' 亿';
  if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(0) + ' 万';
  return n.toFixed(0);
}

const Docs = { loaded: false, loading: null };

/* ------------------------------------------------------------ 时效资料（v6.1）
   避雷针这类「只在几天内有效」的资料：发布 7 天后过期（天数由数据包 meta.ttl_days 给，缺省 7）。
   过期 = 从内存与 IDB 里真正剔除（不是隐藏），并且同步 / 导入时同一判据再拦一次，不能复活。 */
const TTL = { days: 7, dropped: 0 };
function ttlDays() {
  const d = DB.meta && DB.meta.ttl_days;
  return (typeof d === 'number' && d > 0) ? d : TTL.days;
}
function expireTs(x) {
  const t = x && x.expire_at ? Date.parse(x.expire_at) : NaN;
  return Number.isNaN(t) ? 0 : t;
}
/* 没有 expire_at 的资料 = 永久资料，永不判过期（老包迁移安全） */
function isStale(x, now) { const t = expireTs(x); return t > 0 && t <= (now || Date.now()); }
function noteAlerts(nid) { return (DB.alerts || []).filter((a) => a.note_id === nid && !isStale(a)); }
function liveAlerts() { return (DB.alerts || []).filter((a) => !isStale(a)); }

/* 把当前内存里的正文数据拼回 docs 结构（清理过期条目后要整包重写 d7，删的东西才真的从盘上消失） */
function docsPayload() {
  return {
    format: 'v7', kind: 'docs',
    notes: [...DB.notes.values()], note_stocks: DB.note_stocks || [], note_concepts: DB.note_concepts || [],
    excerpts: DB.excerpts || [], excerpt_stocks: DB.excerpt_stocks || [],
    excerpt_concepts: DB.excerpt_concepts || [], excerpt_covers: DB.excerptCovers || [],
    alerts: DB.alerts || [],
    /* 研报必须一起回写：只重写 notes 会把研报从盘上抹掉（内存里还在，重启就没了） */
    reports: [...DB.reports.values()],
    report_stocks: DB.report_stocks || [], report_concepts: DB.report_concepts || [],
    report_forecasts: DB.reportForecasts || [], report_revisions: DB.reportRevisions || [],
    market: DB.market ? DB.market.raw : null,
    rec: DB.rec || null,
    bank_div: DB.bankDiv || null,      /* v9.12：清理过期条目后回写 d7 时必须带上，否则银行数据从盘上被抹掉 */
    meta: {
      notes: DB.notes.size, excerpts: (DB.excerpts || []).length, alerts: (DB.alerts || []).length,
      reports: DB.reports.size,
    },
  };
}

/* 扫一次过期项：内存剔除 + 关联行一起删 + 重写 d7；返回清掉的条数（note 数 + alert 数） */
let purging = null;
function purgeStale(opts = {}) {
  if (purging) return purging;
  purging = (async () => {
    const now = Date.now();
    const deadNotes = [...DB.notes.values()].filter((n) => isStale(n, now));
    const deadAlerts = (DB.alerts || []).filter((a) => isStale(a, now));
    const imported = TTL.dropped || 0;   /* 导入时就被拦掉的条数（d7 里还留着，需要重写才真删） */
    TTL.dropped = 0;
    if (!deadNotes.length && !deadAlerts.length && !imported) return 0;
    const deadIds = new Set(deadNotes.map((n) => n.id));
    for (const id of deadIds) DB.notes.delete(id);
    DB.note_stocks = (DB.note_stocks || []).filter((r) => !deadIds.has(r.nid));
    DB.note_concepts = (DB.note_concepts || []).filter((r) => !deadIds.has(r.nid));
    const deadX = new Set((DB.excerpts || []).filter((x) => deadIds.has(x.nid)).map((x) => String(x.id)));
    DB.excerpts = (DB.excerpts || []).filter((x) => !deadIds.has(x.nid));
    DB.excerpt_stocks = (DB.excerpt_stocks || []).filter((r) => !deadX.has(String(r.xid)));
    DB.excerpt_concepts = (DB.excerpt_concepts || []).filter((r) => !deadX.has(String(r.xid)));
    DB.alerts = (DB.alerts || []).filter((a) => !isStale(a, now) && !deadIds.has(a.note_id));
    if (typeof EXC !== 'undefined') {
      try {
        EXC.load({ notes: [...DB.notes.values()], note_stocks: DB.note_stocks,
          note_concepts: DB.note_concepts, excerpts: DB.excerpts,
          excerpt_stocks: DB.excerpt_stocks, excerpt_concepts: DB.excerpt_concepts });
      } catch (e) { /* ignore */ }
    }
    buildIndexes();
    if (Docs.loaded) {
      /* 内存里已经干净；把干净的正文重写回 d7，盘上那份带过期条目的副本才算真的被删掉 */
      try { await saveJsonGz(activeRid() ? docsKeyFor(activeRid()) : V7.D, docsPayload()); } catch (e) { /* 存储满也不崩 */ }
    }
    const n = deadNotes.length + deadAlerts.length + imported;
    TTL.lastPurge = now;
    if (!opts.silent) toast(`${n} 项时效资料已到期，已移除`);
    if (!opts.noRender && typeof renderSafe === 'function') renderSafe();
    return n;
  })().finally(() => { purging = null; });
  return purging;
}

/* 摘录展示层可能缺席（旧包 / 未接入），统一安全调用 */
function excUI() { return typeof EXCUI !== 'undefined' ? EXCUI : null; }
function excSection(kind, arg) {
  const ui = excUI();
  if (!ui) return null;
  try { return kind === 'note' ? ui.noteSection(arg) : ui.entitySection(arg); }
  catch (e) { return null; }
}
function excCount() { return typeof EXC !== 'undefined' ? EXC.size() : 0; }

/* ------------------------------------------------------------ 取数辅助 */
const getStock = (code) => DB.stocks.get(code);
const getConcept = (cid) => DB.concepts.get(cid);
/* 过期的资料连 id 都取不到（哪怕还没来得及清理，也渲染不出来） */
const getNote = (id) => { const n = DB.notes.get(id); return (!n || isStale(n)) ? undefined : n; };
const getEvent = (id) => DB.events.get(id);
const getReport = (id) => DB.reports.get(String(id));
const getSource = (id) => (id ? DB.sources.get(id) : null);

/* 冲突覆盖标记（v4.1）：摘录所属资料若被更新资料覆盖过（conflicts.source_a = 该 note id），
   返回 { nid, label }，摘录行据此显示中性小字「已由 <label>更新」并跳到新资料；未被覆盖返回 null。
   粒度优先落在「含旧口径原文的那一段摘录」（核心包 excerpt_covers），同一篇资料里
   没有冲突的摘录不加标记；核心包没带明细时才回落到整篇匹配。 */
let coverIdx = new Map();      /* 旧 note id -> { nid, count } */
let coverXid = new Map();      /* 摘录 id   -> 新 note id */
let coverDetail = false;       /* 核心包是否带摘录级明细 */
function rebuildCoverIndex(excerptCovers) {
  coverIdx = new Map();
  coverXid = new Map();
  for (const r of excerptCovers || []) {
    if (Array.isArray(r) && r.length >= 2 && r[0] != null) coverXid.set(String(r[0]), r[1]);
  }
  coverDetail = coverXid.size > 0;
  for (const c of DB.conflicts || []) {
    if (c.source_a == null || c.source_b == null) continue;
    const key = String(c.source_a);
    const cur = coverIdx.get(key);
    if (cur && Number(cur.nid) >= Number(c.source_b)) continue; /* 同一旧资料被多次覆盖时取最新一次 */
    coverIdx.set(key, { nid: c.source_b, count: ((cur && cur.count) || 0) + 1 });
  }
}
/* 覆盖来源资料的短标签：优先「2026/12/9 晚 汇总」这种日期+场次写法，取不到就退回标题 */
function coverLabel(note) {
  const t = note && note.title ? String(note.title) : '';
  const m = t.match(/(\d{4})\s*[\/\-]\s*(\d{1,2})\s*[\/\-]\s*(\d{1,2})[^()（）]*[（(]\s*(早|中|晚)\s*[)）]/);
  if (m) return `${m[1]}/${Number(m[2])}/${Number(m[3])} ${m[4]} 汇总`;
  const d = note && note.date ? String(note.date).match(/^(\d{4})-(\d{2})-(\d{2})/) : null;
  const ds = d ? `${d[1]}/${Number(d[2])}/${Number(d[3])}` : '';
  const kind = note && note.type ? String(note.type) : '';   /* 截标题会把话说半截，用类型 */
  return [ds, kind].filter(Boolean).join(' ') || '新资料';
}
function conflictCover(nid, xid) {
  if (nid == null && xid == null) return null;
  if (xid != null) {
    const to = coverXid.get(String(xid));
    if (to != null) {
      const note = getNote(to);
      return { nid: to, count: 1, label: coverLabel(note) };
    }
    if (coverDetail) return null;   /* 带了明细：这段摘录就是没被覆盖 */
  }
  if (nid == null) return null;
  const hit = coverIdx.get(String(nid));
  if (!hit) return null;
  const to = getNote(hit.nid);
  return { nid: hit.nid, count: hit.count, label: coverLabel(to) };
}
const conceptName = (cid) => (getConcept(cid) || {}).name || '—';
const stockName = (code) => (getStock(code) || {}).name || code;
/* 同一 (code, cid) 只保留一条（强度最高、置信度最高），避免数据侧一旦重复就渲染两行 / 计数翻倍 */
const dedupLinks = (arr) => {
  const m = new Map();
  (arr || []).forEach((l) => {
    if (!l || l.is_active === 0) return;
    const k = `${l.code}|${l.cid}`;
    const prev = m.get(k);
    if (!prev) { m.set(k, l); return; }
    const rank = { 核心: 0, 相关: 1, 边缘: 2 };
    const better = (rank[l.strength] ?? 3) < (rank[prev.strength] ?? 3)
      || ((rank[l.strength] ?? 3) === (rank[prev.strength] ?? 3) && (l.confidence || 0) > (prev.confidence || 0));
    if (better) m.set(k, l);
  });
  return [...m.values()];
};
const linksOfCode = (code) => dedupLinks(IX.linksByCode.get(code));
const linksOfCid = (cid) => dedupLinks(IX.linksByCid.get(cid));
const notesOfCode = (code) => (IX.noteByCode.get(code) || []).map(getNote).filter(Boolean);
const notesOfCid = (cid) => (IX.noteByCid.get(cid) || []).map(getNote).filter(Boolean);
const eventsOfCode = (code) => (IX.eventByCode.get(code) || []).map(getEvent).filter(Boolean);
const eventsOfCid = (cid) => (IX.eventByCid.get(cid) || []).map(getEvent).filter(Boolean);
/* 研报默认列表不含「已撤回」（status=withdrawn），要看全部传 {all:true} */
const liveReport = (r) => !!r && (r.status || 'active') !== 'withdrawn';
const reportsOfCode = (code, opts = {}) => (IX.reportByCode.get(code) || []).map(getReport)
  .filter((r) => r && (opts.all ? true : liveReport(r)));
const reportsOfCid = (cid, opts = {}) => (IX.reportByCid.get(cid) || []).map(getReport)
  .filter((r) => r && (opts.all ? true : liveReport(r)));
/* 研报与某只股票的关系角色：primary（含数据侧写的 primary_coverage）= 主覆盖 / material 实质提及 / incidental 顺带提及 */
const ROLE_LABEL = { primary: '主覆盖', primary_coverage: '主覆盖', material: '实质提及', incidental: '顺带提及' };
/* 数据侧新口径用 primary_coverage，老包是 primary —— 统一折算成内部三分法，避免 individual 页面漏掉新数据 */
const normRole = (r) => {
  const v = String(r || '').trim();
  if (v === 'primary_coverage' || v === 'primary' || v === 'main') return 'primary';
  if (v === 'material') return 'material';
  if (v === 'incidental') return 'incidental';
  return 'primary';
};
function reportRole(rid, code) {
  const role = IX.repRoleByKey && IX.repRoleByKey.get(String(rid) + '|' + code);
  if (role) return normRole(role);
  const row = (DB.report_stocks || []).find((r) => String(r.rid) === String(rid) && r.code === code);
  return normRole(row && row.role);
}
function reportsOfCodeByRole(code) {
  const out = { primary: [], material: [], incidental: [] };
  for (const r of reportsOfCode(code)) {
    const role = reportRole(r.id, code);
    (out[role] || out.primary).push(r);
  }
  return out;
}
/* 某篇研报的主覆盖标的（primary / primary_coverage）：列表摘要与搜索都用它 */
function primaryCodesOfReport(rid) {
  const out = [];
  for (const l of DB.report_stocks) {
    if (String(l.rid) !== String(rid)) continue;
    if (normRole(l.role) !== 'primary') continue;
    if (out.indexOf(l.code) < 0) out.push(l.code);
  }
  return out;
}
function primaryNamesOfReport(rid, limit = 3) {
  const codes = primaryCodesOfReport(rid);
  const names = codes.slice(0, limit).map((c) => stockName(c) || c);
  return { text: names.join('·'), more: codes.length > limit ? codes.length - limit : 0, total: codes.length };
}
const tagsOf = (type, id) => IX.tagsOf.get(`${type}:${id}`) || [];

/* ------------------------------------------------------------ 概念内容分片（v9.3：随同步全量落地）
   概念板块的成分股入选理由按 47 片存在数据包里，同步时一次全部下载并写入本机，
   不做「点开某个概念才下载」。分片只失败时才在概念页兜底补拉一次。 */
const Shards = {
  loaded: new Set(),
  loading: new Map(),
  failed: new Map(),
  status: new Map(),      // cid -> 'loading' | 'ok' | 'error'
};

const shardOfCid = (cid) => {
  const e = IX.thsByCid.get(cid);
  const sid = e && e.shard ? e.shard : null;
  const s = sid ? DB.shards[sid] : null;
  return s && s.url ? s : null;
};
const isShardLoaded = (cid) => {
  const e = IX.thsByCid.get(cid);
  return !!(e && e.shard && Shards.loaded.has(e.shard));
};
const thsIndexOfCid = (cid) => IX.thsByCid.get(cid) || null;
/* v3 分片的行里只存 6 位代码（.SZ/.SH/.BJ 在 stocks 里已经有了，不重复存），这里补回全码。
   核心包一定带全量 stocks，所以正常都命中；极端情况下按代码段兜底猜市场。 */
function guessCode(base) {
  const mk = /^(6|9)/.test(base) ? 'SH' : /^(4|8)/.test(base) ? 'BJ' : 'SZ';
  return `${base}.${mk}`;
}
function fullCodeOf(base) {
  if (base == null) return '';
  if (String(base).includes('.')) return String(base);
  if (!IX.mktByBase) {
    IX.mktByBase = new Map();
    for (const st of DB.stocks.values()) {
      const i = String(st.code).lastIndexOf('.');
      if (i > 0) IX.mktByBase.set(String(st.code).slice(0, i), String(st.code));
    }
  }
  return IX.mktByBase.get(String(base)) || guessCode(String(base));
}
const thsCidsOfCode = (code) => IX.thsByCode.get(code) || [];
/* 股票涉及的概念数：自有关系与同花顺索引并集，未加载分片时也能显示真实数量 */
const conceptCountOfCode = (code) => {
  const set = new Set(linksOfCode(code).map((l) => l.cid));
  for (const cid of thsCidsOfCode(code)) set.add(cid);
  return set.size;
};

/** 链接 id 集合（增量维护，避免每次全表扫描） */
function linkIdSet() {
  if (!DB._linkIds || DB._linkIds.size !== DB.links.length) {
    DB._linkIds = new Set(DB.links.map((l) => l.id));
  }
  return DB._linkIds;
}

/** 只把新增链接挂进索引，不再全量重建 */
function indexLinks(list) {
  const put = (map, key, val) => {
    if (key == null) return;
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(val);
  };
  for (const l of list) { put(IX.linksByCode, l.code, l); put(IX.linksByCid, l.cid, l); }
}

function mergeShard(payload, opts) {
  if (!payload || !payload.shard) return false;
  if (Shards.loaded.has(payload.shard)) return false;
  const sid = payload.shard;
  const defer = !!(opts && opts.defer);
  const seen = linkIdSet();
  const added = [];
  /* v3：列式。date 提到片头 dates[]、basis 去重成 texts[]、强度存 0/1/2、confidence 存整数百分比、
     股票代码去掉市场后缀（用核心包的 stocks 补回来）。文本一字未改，只是换了个装法。 */
  if (payload.v === 3) {
    const srcId = 'S:' + sid;
    if (payload.src) DB.sources.set(srcId, { id: srcId, ...payload.src });
    const cids = payload.cids || [];
    const counts = payload.counts || [];
    const dates = payload.dates || [];
    const texts = payload.texts || [];
    const confs = payload.confs || [];
    const rows = payload.rows || [];
    const STR = ['核心', '相关', '边缘'];
    let k = 0;
    for (let ci = 0; ci < cids.length; ci++) {
      const cid = cids[ci];
      const n = counts[ci] || 0;
      for (let j = 0; j < n && k < rows.length; j++, k++) {
        const r = rows[k];
        const code = fullCodeOf(r[0]);
        const id = `T${cid}_${code}`;
        if (seen.has(id)) continue;
        seen.add(id);
        const l = {
          id, code, cid,
          strength: STR[r[1]] || '相关',
          basis: r[2] >= 0 ? (texts[r[2]] || '') : '',
          confidence: confs.length ? (confs[r[4] || 0] || 0) / 100 : null,
          evidence_level: 'fact', source_id: srcId,
          valid_from: dates[r[3]] ?? null, valid_to: null, is_active: 1,
        };
        DB.links.push(l);
        added.push(l);
      }
    }
  } else if (payload.v === 2) {
    const srcId = 'S:' + sid;
    if (payload.src) DB.sources.set(srcId, { id: srcId, ...payload.src });
    for (const row of payload.links || []) {
      const [code, cid, strength, basis, confidence, validFrom] = row;
      const id = `T${cid}_${code}`;
      if (seen.has(id)) continue;
      seen.add(id);
      const l = {
        id, code, cid, strength, basis, confidence,
        evidence_level: 'fact', source_id: srcId, valid_from: validFrom,
        valid_to: null, is_active: 1,
      };
      DB.links.push(l);
      added.push(l);
    }
  } else {
    for (const src of payload.sources || []) {
      if (src && src.id != null) DB.sources.set(src.id, src);
    }
    for (const l of payload.links || []) {
      if (l && l.id != null && !seen.has(l.id)) { DB.links.push(l); seen.add(l.id); added.push(l); }
    }
  }
  Shards.loaded.add(sid);
  Shards.status.set(sid, 'ok');
  /* 增量索引：批量导入时由调用方最后统一建，避免逐片全量重建 */
  if (!defer && added.length) indexLinks(added);
  return true;
}

/* ------------------------------------------------------------ 分片缓存
   每个分片单独一条记录。原来 47 片塞进同一个键、每次整体重写（写到 24MB 以上），
   手机上会写失败并被静默吞掉，重启后缓存全空——这是「理由无数据」的根因；
   逐片全量重建索引则是「导入后卡顿」的根因。 */
const SHARD_KEY = V7.S;

/** 分片缓存：键为 shard8:<release_id>:<sid>，存 gzip 后的字节（复核第 11 项） */
async function persistShardCache(sid, payload, rid) {
  const ok = await saveJsonGz(SHARD_KEY(sid, rid), payload);
  if (ok !== true) Shards.cacheFailed = (Shards.cacheFailed || 0) + 1;
  return ok === true;
}

/** 本地正文包是否可用：存在 + 能解压 + 与当前 kernel 同版本（审查报告 3.5） */
async function docsReadyLocal(meta) {
  try {
    const m = meta || (typeof DB !== 'undefined' && DB ? DB.meta : null);
    const rid = activeRid() || (m && m.hash ? String(m.hash) : '');
    if (!rid) return false;
    const key = docsKeyFor(rid);
    const raw = await Store.get(key);
    if (raw == null) return false;
    const docs = await loadJsonGz(key);
    if (!docs) return false;
    return docsMatchesKernel(docs, m);
  } catch (e) { return false; }
}

/** 同 hash 判据：hash 相同 + 正文包在且同版本 + 非 force 才算「已是最新」 */
async function sameHashState(headHash, headShards) {
  const hash = headHash ? String(headHash) : '';
  const local = (DB.meta && DB.meta.hash) ? String(DB.meta.hash) : '';
  const total = Object.keys(headShards || {}).length;
  const cached = await countShardCache();
  const same = !!hash && hash === local;
  const docsReady = same ? await docsReadyLocal(DB.meta) : false;
  return { hash, local, total, cached, same, docsReady, complete: same && docsReady };
}

/** 返回 { skip, why, st }：why = hash / docs / force / same */
async function shouldSkipSameHash(headHash, headShards, force) {
  const st = await sameHashState(headHash, headShards);
  if (!st.same) return { skip: false, why: 'hash', st };
  if (!st.docsReady) return { skip: false, why: 'docs', st };
  /* v9.3：概念内容必须整包齐（47/47）才算「已是最新」，缺片就重跑一次补齐 */
  if (st.total && st.cached < st.total) return { skip: false, why: 'shards', st };
  if (force) return { skip: false, why: 'force', st };
  return { skip: true, why: 'same', st };
}

function skipPhaseText(st) {
  return `已是最新（${st.hash}${st.total ? ' · ' + st.total + ' 片' : ''}），未重复写入`;
}

async function loadShardCache(sid, rid) {
  try { return await loadJsonGz(SHARD_KEY(sid, rid)); } catch (e) { return null; }
}

async function countShardCache(rid) {
  try {
    const r = rid || activeRid();
    if (!r) return 0;
    return (await Store.keys('shard8:' + String(r) + ':')).length;
  } catch (e) { return 0; }
}

/** 清掉不属于当前 release_id 的所有分片缓存（含旧版本 shard7:* 与更早的 shard:*） */
async function clearShardCache() {
  Shards.loaded.clear(); Shards.loading.clear(); Shards.status.clear(); Shards.failed.clear();
  const keep = activeRid();
  const keys = await Store.keys('shard8:');
  const keepPrefix = keep ? ('shard8:' + String(keep) + ':') : '';
  for (const k of keys) { if (!keepPrefix || k.indexOf(keepPrefix) !== 0) await Store.del(k); }
  for (const prefix of ['shard7:', 'shard:']) {
    const legacy = await Store.keys(prefix);
    for (const k of legacy) await Store.del(k);
  }
  try { await Store.del('shard_cache'); } catch (e) { /* ignore */ }
  try { await Store.set(V7.LRU, []); } catch (e) { /* ignore */ }
  Shards.cached = keep ? await countShardCache(keep) : 0;
}

/* 启动预热（v9.2）：先按「最近打开过的 3 个概念」把分片载进内存（保证首屏后立刻可读），
   随后在后台把剩余分片全部落盘（3 并发、不阻塞渲染），做到「打开任意概念不再请求网络」。
   v4.1 曾用同步方式把 47 片全下完，把首屏拖慢；这里只串行预热 3 片，其余走空闲后台。 */
const ShardPrefetch = { running: false, done: 0, total: 0, failed: 0 };

async function prefetchRecent(limit = 3) {
  const recent = (State.recentCids || []).slice(0, limit);
  for (const cid of recent) {
    if (!getConcept(cid)) continue;
    if (isShardLoaded(cid)) continue;
    try { await ensureShard(cid); } catch (e) { /* 预热失败不影响首屏 */ }
  }
  Shards.cached = await countShardCache();
}

/** 同步/导入后调用：先补最近 3 片，再把其余分片在后台补齐 */
async function preloadShards() {
  try { await prefetchRecent(3); } catch (e) { /* ignore */ }
  cacheAllShards({ quiet: true }).catch(() => { /* 后台任务 */ });
}

function touchRecentCid(cid) {
  if (cid == null) return;
  const list = State.recentCids || (State.recentCids = []);
  const next = [cid, ...list.filter((x) => x !== cid)].slice(0, 8);
  State.recentCids = next;
  Store.set('recentCids', next);
}

async function ensureShard(cid, opts) {
  const force = !!(opts && opts.force);
  const e = IX.thsByCid.get(cid);
  if (!e || !e.shard) return 'none';
  /* 后台同步会整体替换数据，这期间先不拉分片，等同步结束后由 reloadShardsIfNeeded 补上 */
  if (typeof Sync !== 'undefined' && Sync.running) return 'busy';
  const sid = e.shard;
  if (Shards.loaded.has(sid) && !force) return 'ok';
  if (Shards.loading.has(sid)) return Shards.loading.get(sid);
  const task = (async () => {
    try {
      /* 1) 本地缓存优先：导入过离线包或之前看过，直接秒开，不走网络 */
      if (!force) {
        const cached = await loadShardCache(sid);
        if (cached && mergeShard(cached)) {
          Shards.status.set(sid, 'ok');
          await lruTouch(sid);
          return 'ok';
        }
      }
      /* 2) 网络下载 */
      const meta = DB.shards[sid];
      if (!meta || !meta.url) { Shards.status.set(sid, 'nourl'); return 'nourl'; }
      Shards.status.set(sid, 'loading');
      const text = await httpText(meta.url, { timeoutMs: 12000, tries: 2 });
      await verifySha256(`分片 ${sid} `, text, meta.sha256);
      const payload = JSON.parse(text);
      mergeShard(payload);
      if (!(await persistShardCache(sid, payload))) throw new Error('分片本地缓存写入失败');
      await lruTouch(sid);            /* 只记访问顺序，不再淘汰（v9.2 全量落盘） */
      Shards.status.set(sid, 'ok');
      return 'ok';
    } catch (err) {
      Shards.status.set(sid, 'error');
      Shards.failed.set(sid, String(err && err.message || err));
      return 'error:' + (err && err.message || err);
    } finally {
      Shards.loading.delete(sid);
    }
  })();
  Shards.loading.set(sid, task);
  return task;
}

const codesOfNote = (nid) => DB.note_stocks.filter((r) => r.nid === nid).map((r) => r.code);
const cidsOfNote = (nid) => DB.note_concepts.filter((r) => r.nid === nid).map((r) => r.cid);
const codesOfEvent = (eid) => DB.event_stocks.filter((r) => r.eid === eid).map((r) => r.code);
const cidsOfEvent = (eid) => DB.event_concepts.filter((r) => r.eid === eid).map((r) => r.cid);
const codesOfReport = (rid) => (IX.repCodesByRid && IX.repCodesByRid.get(String(rid)))
  || DB.report_stocks.filter((r) => String(r.rid) === String(rid)).map((r) => r.code);
const cidsOfReport = (rid) => (IX.repCidsByRid && IX.repCidsByRid.get(String(rid)))
  || DB.report_concepts.filter((r) => String(r.rid) === String(rid)).map((r) => r.cid);
/* 预测与评级/目标价变化：详情页按股票分组展示 */
const forecastsOfReport = (rid) => (IX.repForecastByRid && IX.repForecastByRid.get(String(rid)))
  || (DB.reportForecasts || []).filter((f) => String(f.rid) === String(rid));

/* ---- 研报重点数据（v6.3）：评级 / 目标价 / 分财年预测，卡片与详情共用 ----
   口径：只用库里的值，缺就 null；同比只在同一篇报告里「相邻财年都给了」时才算，绝不按增长率外推。 */
const fyNum = (fy) => Number(String(fy == null ? '' : fy).replace(/[^0-9]/g, '')) || 0;
function forecastYears(rid) {
  return [...new Set(forecastsOfReport(rid).map((f) => f.fiscal_year).filter(Boolean))]
    .sort((a, b) => fyNum(a) - fyNum(b));
}
function forecastOf(rid, fy) {
  return forecastsOfReport(rid).find((f) => String(f.fiscal_year) === String(fy)) || null;
}
function growthRate(cur, prev) {
  const a = Number(cur), b = Number(prev);
  if (!isFinite(a) || !isFinite(b) || b === 0) return null;
  return (a / b - 1) * 100;
}
function pctSigned(v, digits = 1) {
  if (v == null || !isFinite(v)) return '';
  const sign = v > 0 ? '+' : (v < 0 ? '-' : '');
  return sign + Math.abs(v).toFixed(digits) + '%';
}
/* 评级/目标价与「前值」的变化文案：中性箭头文字，不用颜色暗示涨跌 */
function changeArrow(cur, prev) {
  const a = Number(cur), b = Number(prev);
  if (!isFinite(a) || !isFinite(b)) return '';
  if (a > b) return '↑';
  if (a < b) return '↓';
  return '=';
}
/* 证据定位：导出包给的是对象（{"target_price":"p2 表1"}），老数据可能是字符串 */
function evidenceText(ev) {
  if (!ev) return '—';
  if (typeof ev === 'string') return ev;
  try {
    const pairs = Object.entries(ev).map(([k, v]) => `${METRIC_LABEL[k] || k}：${v}`);
    return pairs.length ? pairs.join(' · ') : '—';
  } catch (e) { return '—'; }
}
function reportKeyFacts(r) {
  const years = forecastYears(r.id);
  const withEps = years.filter((y) => {
    const f = forecastOf(r.id, y);
    return f && (f.eps != null || f.net_profit != null);
  });
  const latestFy = withEps[0] || years[0] || null;
  const cur = latestFy ? forecastOf(r.id, latestFy) : null;
  const prev = latestFy ? forecastOf(r.id, String(fyNum(latestFy) - 1) + (String(latestFy).includes('E') ? 'E' : '')) : null;
  const tp = r.target_price != null ? Number(r.target_price) : null;
  const tpPrev = r.target_price_from != null ? Number(r.target_price_from) : null;
  return {
    rating: r.rating || null, ratingFrom: r.rating_from || null,
    tp, tpPrev, tpChg: growthRate(tp, tpPrev),
    fy: latestFy,
    eps: cur && cur.eps != null ? Number(cur.eps) : null,
    epsGrowth: cur && prev ? growthRate(cur.eps, prev.eps) : null,
    np: cur && cur.net_profit != null ? Number(cur.net_profit) : null,
    npGrowth: cur && prev ? growthRate(cur.net_profit, prev.net_profit) : null,
    unit: (cur && cur.unit) || '亿元', currency: (cur && cur.currency) || r.target_price_currency || r.currency || 'CNY',
    org: r.org || null, date: r.date || null,
  };
}
/* 卡片首行 chips：评级 / 目标价 / 最新财年 EPS 与净利（带同比）。没有的一律不占位。 */
function reportChips(r, opts = {}) {
  const k = reportKeyFacts(r);
  const el = h('div', { class: 'rchips' });
  if (k.rating) {
    el.append(h('span', { class: `rchip ${opts.muted ? 'muted' : 'strong'}` },
      k.ratingFrom && k.ratingFrom !== k.rating ? `${k.rating}（前次 ${k.ratingFrom}）` : k.rating));
  }
  if (k.tp != null) {
    const t = `目标价 ${fixed(k.tp)}${k.currency === 'CNY' ? ' 元' : ' ' + k.currency}`;
    el.append(h('span', { class: 'rchip' }, k.tpPrev != null && k.tpPrev !== k.tp
      ? `${t}（前次 ${fixed(k.tpPrev)}，${pctSigned(k.tpChg)}）` : t));
  }
  if (k.eps != null) {
    el.append(h('span', { class: 'rchip' }, `${k.fy || ''} EPS ${fixed(k.eps)}${k.epsGrowth != null ? `（${pctSigned(k.epsGrowth)}）` : ''}`));
  }
  if (k.np != null) {
    el.append(h('span', { class: 'rchip' }, `净利 ${num(k.np)} ${k.unit}${k.npGrowth != null ? `（${pctSigned(k.npGrowth)}）` : ''}`));
  }
  return el.childNodes.length ? el : null;
}
const revisionsOfReport = (rid) => (DB.reportRevisions || []).filter((v) => String(v.rid) === String(rid));
const forecastsOfCode = (code) => (DB.reportForecasts || []).filter((f) => f.code === code);

function timelineOf({ code, cid, kinds } = {}) {
  const items = [];
  const want = kinds || ['note', 'event', 'report'];
  /* 注意：条目自身可能自带 kind 字段（资料分类，如「政策」），必须放在展开之后覆盖，
     否则列表点进去会 push 一个 type='政策' 的视图，DETAILS['政策'] 不是函数 → 整页点不动。 */
  const push = (kind, arr) => arr.forEach((x) => items.push({ ...x, kind }));
  if (!code && cid == null) {
    if (want.includes('note')) push('note', [...DB.notes.values()].filter((n) => !isStale(n)));
    if (want.includes('event')) push('event', [...DB.events.values()]);
    if (want.includes('report')) push('report', [...DB.reports.values()].filter(liveReport));
  }
  if (code) {
    if (want.includes('note')) push('note', notesOfCode(code));
    if (want.includes('event')) push('event', eventsOfCode(code));
    if (want.includes('report')) push('report', reportsOfCode(code));
  }
  if (cid != null) {
    if (want.includes('note')) push('note', notesOfCid(cid));
    if (want.includes('event')) push('event', eventsOfCid(cid));
    if (want.includes('report')) push('report', reportsOfCid(cid));
  }
  items.sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')) || (b.id || 0) - (a.id || 0));
  return items;
}

/* 搜索串 */
function searchText(...parts) {
  return parts.filter(Boolean).join(' ').toLowerCase();
}
/* 勾选归一：NFKC（全角Ａ→A）+ 连续空格压缩 + 小写，只用于匹配，不改展示 */
function normKw(v) {
  try {
    return String(v == null ? '' : v).normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase();
  } catch (e) {
    return String(v == null ? '' : v).toLowerCase();
  }
}
function matchStock(s, kw) {
  const hay = searchText(s.code, s.name, s.alias, s.pinyin, s.pinyin_full, s.industry, s.profile, s.my_view,
    tagsOf('stock', s.code).join(' '));
  return normKw(hay).includes(normKw(kw)) || hay.includes(kw);
}
function matchConcept(c, kw) {
  const hay = searchText(c.name, c.alias, c.keywords, c.category, c.definition, c.chain_note,
    tagsOf('concept', c.id).join(' '));
  return normKw(hay).includes(normKw(kw)) || hay.includes(kw);
}

/* ------------------------------------------------------------ 变更队列（App 端编辑）
   v6.2 修的是「写完就以为存住了」：
     · 每条操作带 op_id + created_at，落盘成功才算成功，失败保留表单让用户重试；
     · applyOp 按 op.op 分派 upsert / delete / verify，不再是「只认 table」；
     · 回放放在 mergeDocs 之后（docs 包会整体替换 notes/reports），且操作本身幂等，
       所以重复回放不会产生重复数据。 */
const Changes = {
  ops: [],
  count() { return this.ops.length; },
  clear() { this.ops = []; return persistChanges(); },
  has(opId) { return !!opId && this.ops.some((o) => o.op_id === opId); },
  payload() {
    return { app: 'stockdb', exported_at: new Date().toISOString(), count: this.ops.length, ops: this.ops };
  },
};
async function persistChanges() {
  try { return await Store.set('changes', Changes.ops); } catch (e) { return false; }
}

/* 本地写入后同步内存结构 */
function localUpsert(map, obj, key = 'id') {
  const k = obj[key];
  const old = map.get(k);
  const ts = nowStr();
  map.set(k, {
    ...(old || {}), ...obj, [key]: k,
    created_at: (old && old.created_at) || obj.created_at || ts,
    updated_at: ts,
  });
  return map.get(k);
}
function opFail(msg) { const e = new Error(msg); e.opError = true; throw e; }
const OP_TABLES = new Set(['stocks', 'concepts', 'links', 'notes', 'events', 'reports', 'views', 'metrics', 'financials', 'business']);
/* 主键可能是数字（包内 id）也可能是字符串（本地 uid），读写两边都按这两种找 */
function mapGet(map, id) {
  if (map.has(id)) return map.get(id);
  if (map.has(String(id))) return map.get(String(id));
  const n = Number(id);
  if (!Number.isNaN(n) && map.has(n)) return map.get(n);
  return undefined;
}
function mapKey(map, id) {
  if (map.has(id)) return id;
  if (map.has(String(id))) return String(id);
  const n = Number(id);
  if (!Number.isNaN(n) && map.has(n)) return n;
  return id;
}
function mapDelete(map, id) {
  const k = mapKey(map, id);
  if (!map.has(k)) return false;
  map.delete(k);
  return true;
}

/** 研报 upsert：稳定 id（包内数字 id / 本地 rep_ 前缀），关联带角色与证据 */
function upsertReport(d) {
  const id = String(d.id != null && d.id !== '' ? d.id : uid('rep'));
  const rec = { ...d, id };
  delete rec.stocks; delete rec.concept_ids; delete rec.coverage;
  if (!rec.status) rec.status = 'active';
  if (!rec.review_status) rec.review_status = 'pending';
  localUpsert(DB.reports, rec, 'id');
  const cov = Array.isArray(d.coverage) && d.coverage.length
    ? d.coverage
    : (Array.isArray(d.stocks) ? d.stocks.map((s) => (typeof s === 'string' ? { code: s, role: 'primary' } : s)) : []);
  DB.report_stocks = (DB.report_stocks || []).filter((r) => String(r.rid) !== id);
  for (const s of cov) {
    if (!s) continue;
    const code = normCode(typeof s === 'string' ? s : s.code || '');
    if (!code) continue;
    DB.report_stocks.push({ rid: id, code, role: normRole(s.role), evidence: s.evidence || null });
  }
  DB.report_concepts = (DB.report_concepts || []).filter((r) => String(r.rid) !== id);
  const cids = Array.isArray(d.concepts) && d.concepts.length ? d.concepts
    : (Array.isArray(d.concept_ids) ? d.concept_ids : []);
  for (const c of cids) {
    const isObj = c && typeof c === 'object';
    const cid = isObj ? (c.cid != null ? c.cid : c.id) : c;
    if (cid == null || cid === '') continue;
    DB.report_concepts.push({ rid: id, cid: Number(cid) || cid, role: normRole(isObj && c.role) });
  }
  return id;
}

function applyOp(op) {
  const kind = String((op && op.op) || 'upsert').toLowerCase();
  const table = op && op.table;
  const d = (op && op.data) || {};
  try {
    if (!table) opFail('操作缺少 table');
    if (kind === 'delete') return applyDelete(table, d);
    if (kind === 'verify') return applyVerify(table, d);
    if (kind !== 'upsert') opFail('不认识的操作类型：' + kind);
    if (!OP_TABLES.has(table)) opFail('不支持写入的表：' + table);
    switch (table) {
      case 'stocks': {
        const s = localUpsert(DB.stocks, d, 'code');
        if (d.name) s.pinyin = '';
        break;
      }
      case 'concepts': {
        const c = d.id ? DB.concepts.get(d.id) : [...DB.concepts.values()].find((x) => x.name === d.name);
        if (c) localUpsert(DB.concepts, { ...d, id: c.id }, 'id');
        else {
          const id = Math.max(0, ...[...DB.concepts.keys()]) + 1;
          DB.concepts.set(id, { ...d, id, created_at: nowStr(), updated_at: nowStr() });
        }
        break;
      }
      case 'links': {
        const cid = [...DB.concepts.values()].find((x) => x.name === d.concept)?.id;
        if (!cid) opFail('概念不存在：' + (d.concept || ''));
        const l = DB.links.find((x) => x.code === d.code && x.cid === cid);
        if (l) Object.assign(l, d, { cid, updated_at: nowStr() });
        else DB.links.push({ id: uid('l'), code: d.code, cid, strength: d.strength || '相关',
          basis: d.basis, evidence_level: d.evidence_level || 'inference', confidence: d.confidence ?? 0.6,
          is_active: 1, created_at: nowStr(), updated_at: nowStr() });
        break;
      }
      case 'notes': {
        const id = d.id || uid('n');
        localUpsert(DB.notes, { ...d, id }, 'id');
        DB.note_stocks = DB.note_stocks.filter((r) => r.nid !== id);
        DB.note_concepts = DB.note_concepts.filter((r) => r.nid !== id);
        (d.stocks || []).forEach((code) => DB.note_stocks.push({ nid: id, code }));
        (d.concept_ids || []).forEach((cid) => DB.note_concepts.push({ nid: id, cid }));
        break;
      }
      case 'events': {
        const id = d.id || uid('e');
        localUpsert(DB.events, { ...d, id }, 'id');
        DB.event_stocks = DB.event_stocks.filter((r) => r.eid !== id);
        DB.event_concepts = DB.event_concepts.filter((r) => r.eid !== id);
        (d.stocks || []).forEach((code) => DB.event_stocks.push({ eid: id, code }));
        (d.concept_ids || []).forEach((cid) => DB.event_concepts.push({ eid: id, cid }));
        break;
      }
      case 'reports': { upsertReport(d); break; }
      case 'views': {
        /* 幂等：同 id 覆盖，不再 unshift 追加 */
        const id = String(d.id || uid('v'));
        const i = DB.views.findIndex((x) => String(x.id) === id);
        if (i >= 0) DB.views[i] = { ...DB.views[i], ...d, id: DB.views[i].id };
        else DB.views.unshift({ ...d, id, created_at: d.created_at || nowStr() });
        break;
      }
      case 'metrics': case 'financials': case 'business': {
        const arr = table === 'metrics' ? DB.metrics : table === 'financials' ? DB.financials : DB.business;
        if (d.id) {
          const i = arr.findIndex((x) => String(x.id) === String(d.id));
          if (i >= 0) arr[i] = { ...arr[i], ...d, id: arr[i].id };
          else arr.push({ ...d, created_at: nowStr() });
        } else arr.push({ ...d, id: uid(table[0]), created_at: nowStr() });
        break;
      }
      default: opFail('不支持写入的表：' + table);
    }
    return { ok: true };
  } catch (e) {
    return { ok: false, err: (e && e.message) || String(e), op };
  }
}

function applyDelete(table, d) {
  const id = d.id != null ? d.id : (d.code != null ? d.code : null);
  try {
    if (id == null) opFail('删除操作缺少 id');
    const dropRel = (arr, col) => arr.filter((r) => String(r[col]) !== String(id));
    switch (table) {
      case 'notes':
        if (!mapDelete(DB.notes, id)) return { ok: true, missing: true };
        DB.note_stocks = dropRel(DB.note_stocks, 'nid');
        DB.note_concepts = dropRel(DB.note_concepts, 'nid');
        if (typeof EXC !== 'undefined') { try { EXC.dropNote(id); } catch (e) { /* ignore */ } }
        break;
      case 'events':
        if (!mapDelete(DB.events, id)) return { ok: true, missing: true };
        DB.event_stocks = dropRel(DB.event_stocks, 'eid');
        DB.event_concepts = dropRel(DB.event_concepts, 'eid');
        break;
      case 'reports':
        if (!mapDelete(DB.reports, id)) return { ok: true, missing: true };
        DB.report_stocks = dropRel(DB.report_stocks, 'rid');
        DB.report_concepts = dropRel(DB.report_concepts, 'rid');
        break;
      case 'metrics': case 'financials': case 'business': case 'views': {
        const arr = table === 'metrics' ? DB.metrics : table === 'financials' ? DB.financials
          : table === 'business' ? DB.business : DB.views;
        const next = arr.filter((x) => String(x.id) !== String(id));
        if (next.length === arr.length) return { ok: true, missing: true };
        if (table === 'metrics') DB.metrics = next;
        else if (table === 'financials') DB.financials = next;
        else if (table === 'business') DB.business = next;
        else DB.views = next;
        break;
      }
      case 'links': {
        const cid = d.cid != null ? d.cid : [...DB.concepts.values()].find((x) => x.name === d.concept)?.id;
        const next = DB.links.filter((x) => !(x.code === d.code && (cid == null || x.cid === cid)));
        if (next.length === DB.links.length) return { ok: true, missing: true };
        DB.links = next;
        break;
      }
      case 'stocks': opFail('不支持删除股票主数据（请用「归档」）');
      default: opFail('不支持删除的表：' + table);
    }
    return { ok: true };
  } catch (e) {
    return { ok: false, err: (e && e.message) || String(e), op: { op: 'delete', table, data: d } };
  }
}

/* 核验状态：老队列写的是 {verified:true}，这里统一折算成 review_status，避免留下 verified 临时字段 */
function applyVerify(table, d) {
  const id = d.id != null ? d.id : d.nid != null ? d.nid : d.rid != null ? d.rid : d.code;
  try {
    const maps = { notes: DB.notes, events: DB.events, reports: DB.reports, concepts: DB.concepts, stocks: DB.stocks };
    const map = maps[table];
    if (!map) opFail('不支持核验的表：' + table);
    const rec = mapGet(map, id);
    if (!rec) opFail('核验失败：记录不存在（' + id + '）');
    const state = (d.verified === true || d.verified === 'true' || d.review_status === 'approved') ? 'approved' : 'pending';
    map.set(mapKey(map, id), { ...rec, review_status: state, updated_at: nowStr() });
    return { ok: true, review_status: state };
  } catch (e) {
    return { ok: false, err: (e && e.message) || String(e), op: { op: 'verify', table, data: d } };
  }
}

/** 批量应用（索引只重建一次）。返回 {done, failed, errors} */
function applyOps(ops, opts = {}) {
  let done = 0, failed = 0;
  const errors = [];
  for (const op of ops || []) {
    const r = applyOp(op);
    if (r.ok) done += 1;
    else { failed += 1; if (errors.length < 5) errors.push(r.err); }
  }
  if (!opts.deferIndex) buildIndexes();
  return { done, failed, errors };
}
/** 回放本地队列：幂等，可以在 kernel 落地后和 docs 合并后各跑一次 */
function replayLocalOps() {
  if (!Changes.ops.length) return { done: 0, failed: 0, errors: [] };
  return applyOps(Changes.ops);
}
function nowStr() { return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'); }

/* 三个写入口统一：先把操作落盘，落盘成功才改内存；任何一步失败都不留「看起来存住了」的假象 */
async function pushOp(op) {
  const rec = { ...op, op_id: op.op_id || uid('op'), created_at: op.created_at || new Date().toISOString() };
  if (Changes.has(rec.op_id)) return { ok: true, dup: true };
  Changes.ops.push(rec);
  const saved = await persistChanges();
  if (!saved) {
    Changes.ops.pop();
    toast('本地保存失败（存储空间可能已满），这条修改没有写入', true);
    return { ok: false, err: 'persist' };
  }
  const applied = applyOp(rec);
  if (!applied.ok) {
    Changes.ops = Changes.ops.filter((x) => x.op_id !== rec.op_id);
    await persistChanges();
    toast('保存失败：' + applied.err, true);
    return applied;
  }
  buildIndexes();
  return { ok: true };
}
async function record(table, data) { return pushOp({ op: 'upsert', table, data }); }
async function recordDelete(table, data) { return pushOp({ op: 'delete', table, data }); }
async function recordVerify(table, keyName, keyVal, verified) {
  return pushOp({ op: 'verify', table, data: { [keyName]: keyVal, verified } });
}

/* ------------------------------------------------------------ 组件 */
function navbar({ title, large, subtitle, left, right }) {
  const nav = h('div', { class: 'navbar' });
  const row = h('div', { class: 'navbar-row' },
    left ? h('button', { class: 'nav-btn left', onClick: left.onClick }, left.icon ? icon(left.icon) : null, left.label) : h('span', { class: 'nav-btn' }),
    h('div', { class: 'navbar-title' }, title),
    right ? h('button', { class: 'nav-btn right', onClick: right.onClick, 'aria-label': right.label || '' }, right.label, right.icon ? icon(right.icon) : null) : h('span', { class: 'nav-btn' }));
  nav.append(row);
  if (large) {
    nav.append(h('div', { class: 'large-title' },
      h('h1', null, large),
      subtitle ? h('p', null, subtitle) : null));
  }
  return nav;
}

/* 输入防抖：每个按键都同步重绘整页（列表可能有上千行）会掉帧。
   110ms 是「手上打字不会卡」和「松手立刻出结果」的折中；清空按钮与敲回车仍然立即生效。 */
function debounce(fn, ms) {
  let t = 0;
  const wrapped = function (...args) { clearTimeout(t); t = setTimeout(() => fn.apply(null, args), ms); };
  wrapped.flush = (...args) => { clearTimeout(t); fn.apply(null, args); };
  wrapped.cancel = () => clearTimeout(t);
  return wrapped;
}

function searchField(placeholder, onInput, value = '', id = '') {
  const input = h('input', { type: 'search', placeholder, value, autocomplete: 'off', enterkeyhint: 'search' });
  if (id) input.id = id;
  const fire = debounce(onInput, 110);
  const clear = h('button', { class: 'clear', html: I.x, style: { display: value ? '' : 'none' }, onClick: () => { fire.cancel(); input.value = ''; clear.style.display = 'none'; onInput(''); input.focus(); } });
  input.addEventListener('input', () => {
    clear.style.display = input.value ? '' : 'none';
    fire(input.value.trim());
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); fire.flush(input.value.trim()); }
  });
  const field = h('div', { class: 'field' }, h('span', { class: 'ico', html: I.search }), input, clear);
  return { el: h('div', { class: 'searchbar' }, field), input };
}

function seg(options, value, onChange) {
  const el = h('div', { class: 'seg' });
  options.forEach((o) => {
    const b = h('button', { class: o.value === value ? 'on' : '', onClick: () => { if (o.value !== value) { onChange(o.value); } } }, o.label);
    el.append(b);
  });
  return el;
}

function chips(options, value, onChange) {
  const el = h('div', { class: 'chips' });
  options.forEach((o) => el.append(h('button', { class: `chip ${o.value === value ? 'on' : ''}`, onClick: () => onChange(o.value) }, o.label, o.count != null ? h('span', { class: 'chip-n' }, o.count) : null)));
  return el;
}

function group(title, rows, more) {
  /* 空分组返回占位节点：直接 body.append(group(...)) 时不会把 null 渲染成文字 */
  if (!rows || !rows.length) return h('div', { style: { display: 'none' } });
  return h('div', { class: 'group' },
    title ? h('div', { class: 'group-head' }, h('span', null, title), more ? h('button', { class: 'more', onClick: more.onClick }, more.label) : null) : null,
    h('div', { class: 'card' }, rows));
}

function row({ title, sub, right, lead, onClick, cls = '', subCls = 'clamp2', top = null }) {
  const hasChev = right && right.querySelector && right.querySelector('.chev');
  const el = h(onClick ? 'button' : 'div', { class: `row ${onClick ? 'tap' : ''} ${cls}`, onClick },
    lead ? h('span', { class: 'lead', html: I[lead] || '' }) : null,
    h('span', { class: 'grow' },
      top || null,
      /* 行内容来自数据（含导入包），统一消毒：只放行 span/mark/i/b 这类内联标记 */
      h('span', { class: 't1 clamp2', html: sanitizeHtml(title) }),
      sub ? h('span', { class: `t2 ${subCls}`, html: sanitizeHtml(sub) }) : null),
    right ? h('span', { class: 'row-right' }, right) : null,
    onClick && !hasChev ? h('span', { class: 'chev', html: I.chev }) : null);
  return el;
}

/* 长列表分块渲染（v5.1）：一次建上千行 = 上千次 layout，首屏必然慢。
   现在首屏只建 80 行，滚动接近底部（IntersectionObserver + 600px 预取）再追加 60 行，
   所以「首屏可渲染节点数」与概念有多少只股票基本脱钩。 */
const CHUNK_FIRST = 80;
const CHUNK_MORE = 60;

function chunkCard(items, opts = {}) {
  const make = opts.make || null;
  const count = make ? (typeof items === 'number' ? items : (items && items.length) || 0)
    : (items.length || 0);
  const first = opts.first || CHUNK_FIRST;
  const step = opts.more || CHUNK_MORE;
  const card = h('div', { class: 'card' });
  const sentinel = h('div', { class: 'chunk-sentinel', 'data-sentinel': '1' });
  let shown = 0;
  let io = null;
  const paint = () => {
    const n = shown === 0 ? first : step;
    const end = Math.min(count, shown + n);
    const frag = document.createDocumentFragment();
    for (let i = shown; i < end; i++) frag.append(make ? make(i) : items[i]);
    card.insertBefore(frag, sentinel);
    shown = end;
    if (shown >= count) {
      if (io) { io.disconnect(); io = null; }
      if (sentinel.parentNode) sentinel.remove();
    }
  };
  card.append(sentinel);
  paint();
  if (shown < count && typeof IntersectionObserver === 'function') {
    /* 卡片此刻还没进 DOM，滚动容器要等下一帧才找得到（列表与详情各自是 .scroll 内的独立滚动区） */
    requestAnimationFrame(() => {
      if (!sentinel.isConnected || shown >= count) return;
      const root = card.closest('.scroll');
      io = new IntersectionObserver((es) => {
        if (es.some((e) => e.isIntersecting)) paint();
      }, { root: root || null, rootMargin: '600px 0px' });
      io.observe(sentinel);
      OBS.push(io);
    });
  } else if (shown < count) {
    /* 没有 IntersectionObserver（极老内核）：退回按钮式分批 */
    const more = h('button', { class: 'btn small block paged-more' }, '继续加载');
    more.addEventListener('click', (e) => { e.stopPropagation(); paint(); if (shown >= count) more.remove(); });
    card.append(more);
  }
  return card;
}

/* group() 的长列表版本：超过 80 行分块渲染。
   lazy 模式（{make(i)}）连行元素都不预先建：1471 只股票的概念若先建 1471 个 row，
   分块就只是「建完再藏」，省不下主线程时间。 */
function groupOrPaged(title, rows, more, lazy) {
  const isLazy = !!(lazy && typeof lazy.make === 'function');
  const count = isLazy ? (typeof rows === 'number' ? rows : (rows && rows.length) || 0)
    : ((rows && rows.length) || 0);
  if (!count) return h('div', { style: { display: 'none' } });
  if (!isLazy && count <= CHUNK_FIRST) return group(title, rows, more);
  return h('div', { class: 'group' },
    title ? h('div', { class: 'group-head' }, h('span', null, title),
      more ? h('button', { class: 'more', onClick: more.onClick }, more.label) : null) : null,
    isLazy ? chunkCard(count, { make: lazy.make }) : chunkCard(rows));
}

function emptyState(title, desc, action) {
  return h('div', { class: 'empty' }, h('span', { class: 'ico', html: I.empty }),
    h('h3', null, title), desc ? h('p', null, desc) : null,
    action ? h('button', { class: 'btn small primary', onClick: action.onClick }, action.label) : null);
}

const EV_LABEL = { fact: '事实', rumor: '传闻', inference: '推断' };
function evBadge(level) {
  const l = level || 'fact';
  return h('span', { class: `badge ev-${l}` }, EV_LABEL[l] || l);
}
function strengthBadge(s) {
  const cls = s === '核心' ? 'core' : s === '相关' ? 'rel' : 'edge';
  return h('span', { class: `badge ${cls}` }, s || '相关');
}
function confText(c) { return c == null ? '' : `可信 ${Math.round(Number(c) * 100)}%`; }
function pendingBadge(x) {
  return x && x.review_status === 'pending' ? h('span', { class: 'badge warn' }, '待核实') : null;
}
function importance(n) {
  const el = h('span', { class: 'imp' });
  for (let i = 1; i <= 5; i++) el.append(h('i', { class: i <= (n || 3) ? 'on' : '' }));
  return el;
}

function toast(msg, isErr) {
  const host = $('#toastHost');
  const t = h('div', { class: `toast ${isErr ? 'err' : ''}` }, msg);
  host.append(t);
  requestAnimationFrame(() => t.classList.add('show'));
  setTimeout(() => { t.classList.remove('show'); setTimeout(() => t.remove(), 300); }, isErr ? 3200 : 2000);
}

function sheet({ title, body, onSubmit, submitLabel = '完成', danger, plain, hideCancel, onCancel }) {
  const submit = onSubmit || (() => true);
  const host = $('#sheetHost');
  const mask = h('div', { class: 'sheet-mask' });
  let answered = false;    /* 提交或主动取消之后不再回调 onCancel */
  /* 提交可以是异步的（落盘成功才关窗）：await 期间禁用按钮，返回 false 就留在弹层里 */
  const runSubmit = async () => {
    btnSubmit.disabled = true;
    let r;
    try { r = submit(); if (r && typeof r.then === 'function') r = await r; }
    catch (e) { r = false; toast((e && e.message) || '保存失败', true); }
    finally { btnSubmit.disabled = false; }
    if (r !== false) { answered = true; close(); }
  };
  const btnSubmit = plain
    ? h('button', { class: 'strong', onClick: () => close() }, submitLabel)
    : h('button', { class: 'strong', onClick: runSubmit }, submitLabel);
  const el = h('div', { class: 'sheet' },
    h('div', { class: 'sheet-grab' }),
    h('div', { class: 'sheet-nav' },
      hideCancel ? h('span', { style: { width: '44px' } }) : h('button', { onClick: close }, '取消'),
      h('div', { class: 'title' }, title),
      btnSubmit),
    h('div', { class: 'sheet-body' }, body));
  mask.append(el);
  host.append(mask);
  requestAnimationFrame(() => mask.classList.add('show'));
  function close() {
    mask.classList.remove('show');
    setTimeout(() => mask.remove(), 280);
    if (!answered && onCancel) { answered = true; try { onCancel(); } catch (e) { /* 回调异常不影响关闭 */ } }
  }
  mask.addEventListener('click', (e) => { if (e.target === mask) close(); });
  if (danger) {
    let armed = false;
    const b = h('button', { class: 'btn danger block', onClick: () => {
      if (!armed) { armed = true; b.textContent = '再次点击确认删除'; return; }
      danger(); close();
    } }, '删除');
    el.querySelector('.sheet-body').append(h('div', { class: 'form-group', style: { marginTop: '18px' } }, b));
  }
  return { close, el };
}

/* 通用表单：fields = [{key,label,type,options,placeholder,hint,rows}] */
function formSheet({ title, fields, values = {}, onSubmit, submitLabel, danger }) {
  const state = { ...values };
  const body = h('div');
  fields.forEach((f) => {
    const g = h('div', { class: 'form-group' }, h('label', null, f.label));
    if (f.type === 'textarea') {
      const ta = h('textarea', { placeholder: f.placeholder || '', rows: f.rows || 4 }, state[f.key] || '');
      ta.addEventListener('input', () => { state[f.key] = ta.value; });
      g.append(h('div', { class: 'form-card' }, h('div', { class: 'f-col' }, ta)));
    } else if (f.type === 'select') {
      const sel = h('select', null, f.options.map((o) => h('option', { value: o.value, selected: String(state[f.key]) === String(o.value) }, o.label)));
      sel.addEventListener('change', () => { state[f.key] = sel.value; });
      g.append(h('div', { class: 'form-card' }, h('div', { class: 'f-row plain' }, sel)));
    } else if (f.type === 'seg') {
      const box = h('div', { class: 'seg-mini' });
      const paint = () => $$('button', box).forEach((b) => b.classList.toggle('on', b.dataset.v === String(state[f.key])));
      f.options.forEach((o) => box.append(h('button', { data: { v: o.value }, class: String(state[f.key]) === String(o.value) ? 'on' : '', onClick: () => { state[f.key] = o.value; paint(); } }, o.label)));
      g.append(h('div', { class: 'form-card' }, box));
    } else if (f.type === 'multi') {
      const picker = multiPicker(f.options(), state[f.key] || [], (v) => { state[f.key] = v; });
      g.append(h('div', { class: 'form-card' }, picker));
    } else {
      const inp = h('input', { type: f.type === 'number' ? 'number' : f.type === 'date' ? 'date' : 'text', placeholder: f.placeholder || f.label, value: state[f.key] ?? '', step: f.step || 'any' });
      inp.addEventListener('input', () => {
        state[f.key] = f.type === 'number' ? (inp.value === '' ? null : Number(inp.value)) : inp.value;
      });
      g.append(h('div', { class: 'form-card' }, h('div', { class: 'f-row plain' }, inp, f.unit ? h('span', { class: 'unit' }, f.unit) : null)));
    }
    if (f.hint) g.append(h('div', { class: 'hint' }, f.hint));
    body.append(g);
  });
  return sheet({ title, body, submitLabel, danger, onSubmit: () => onSubmit(state) });
}

function multiPicker(allOptions, selected, onChange) {
  const sel = [...selected];
  const box = h('div', { class: 'multi' });
  const chipBox = h('div', { class: 'multi-chips' });
  const input = h('input', { placeholder: '输入名称或代码搜索添加', autocomplete: 'off' });
  const sugg = h('div', { class: 'sugg' });
  const paint = () => {
    chipBox.innerHTML = '';
    if (!sel.length) chipBox.append(h('span', { class: 'multi-empty' }, '未关联'));
    sel.forEach((v) => {
      const label = allOptions.find((o) => o.value === v)?.label || v;
      chipBox.append(h('button', { class: 'multi-chip', onClick: () => { sel.splice(sel.indexOf(v), 1); onChange([...sel]); paint(); } }, label, h('span', { html: I.x })));
    });
  };
  const paintSugg = (kw) => {
    sugg.innerHTML = '';
    if (!kw) return;
    allOptions.filter((o) => !sel.includes(o.value) && o.label.toLowerCase().includes(kw.toLowerCase()))
      .slice(0, 8).forEach((o) => sugg.append(h('button', { onClick: () => { sel.push(o.value); onChange([...sel]); input.value = ''; paint(); paintSugg(''); } }, o.label)));
  };
  input.addEventListener('input', () => paintSugg(input.value.trim()));
  box.append(chipBox, h('div', { class: 'picker-add' }, input), sugg);
  paint();
  return box;
}

const stockOptions = () => [...DB.stocks.values()].map((s) => ({ value: s.code, label: `${s.name} ${s.code}` }));
const conceptOptions = () => [...DB.concepts.values()].map((c) => ({ value: c.id, label: c.name }));

/* ------------------------------------------------------------ 路由 */
const State = {
  tab: 'concepts',
  stack: [],
  filters: { concepts: { cat: 'all', kw: '' }, stocks: { mkt: 'all', kw: '', sort: 'code' },
    timeline: { kind: 'note', kw: '', cred: 'all', type: 'all', rating: 'all', fy: 'all',
      org: 'all', days: 'all', tpMin: null, tpMax: null, open: false },
    search: { scope: 'all', kw: '' },
    rec: { runId: null } },
  recent: [],
  settings: {
    theme: 'auto', syncUrl: DEFAULT_SYNC,
    lastSync: '', lastHash: '',          /* lastSync 保留：老设置里的字段名 */
    lastMasterSyncAt: '', lastDocsAt: '', lastReportImportAt: '',
  },
};
const TABS = [
  { id: 'concepts', label: '概念', icon: 'concepts' },
  { id: 'stocks', label: '股票', icon: 'stocks' },
  { id: 'timeline', label: '资料', icon: 'timeline' },
  { id: 'search', label: '搜索', icon: 'search' },
  { id: 'rec', label: '机会', icon: 'rec' },
  { id: 'settings', label: '设置', icon: 'settings' },
];

function renderTabs() {
  const bar = $('#tabbar');
  bar.innerHTML = '';
  TABS.forEach((t) => bar.append(h('button', { class: `tab-item ${State.tab === t.id ? 'active' : ''}`, onClick: () => go(t.id) }, h('span', { class: 'ico', html: I[t.icon] }), h('span', null, t.label))));
}
function go(tab) { State.tab = tab; State.stack = []; render(); }
function push(view) { State.stack.push(view); render(); }
function pop() { State.stack.pop(); render(); }
const isWide = () => window.matchMedia('(min-width: 840px)').matches;

let listScroll = {};
let rendering = false;
/* 用户正在输入时被推迟的一次整页重绘（失焦后补上）；也用于「宽度跨过宽屏阈值」的延迟重排 */
let pendingRender = false;

/* 可编辑元素判定：INPUT / TEXTAREA / SELECT / contenteditable。
   只要有它在焦点上，任何自动重绘都可能把它换成新节点 → 失焦 → 软键盘自动收起。 */
function isEditingEl(el) {
  if (!el || el === document.body || el === document.documentElement) return false;
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return el.isContentEditable === true;
}
function isEditing() { return isEditingEl(document.activeElement); }

/* 焦点定位：优先 id，其次 data-* 属性，最后退回「从 body 起的子节点索引路径」。
   节点被整页重建后这三条都能定位到同一个语义位置。 */
function domPath(el) {
  const path = [];
  let node = el;
  while (node && node !== document.body && node.parentNode) {
    path.unshift(Array.prototype.indexOf.call(node.parentNode.children, node));
    node = node.parentNode;
  }
  return node === document.body ? path : null;
}
function elByPath(path) {
  if (!path || !path.length) return null;
  let node = document.body;
  for (const i of path) {
    if (!node || !node.children || !node.children[i]) return null;
    node = node.children[i];
  }
  return node;
}
function cssEsc(v) { return String(v).replace(/["\\]/g, '\\$&'); }

/* 重绘前记录焦点、取值、选区与滚动位置；重绘后原样还回去 */
function captureFocus() {
  const el = document.activeElement;
  if (!isEditingEl(el)) return null;
  const snap = { tag: String(el.tagName || '').toUpperCase(), id: el.id || '', attrs: {}, type: '', value: null, selStart: null, selEnd: null, path: null };
  try { snap.type = el.getAttribute('type') || ''; } catch (e) { /* 忽略 */ }
  try { snap.value = 'value' in el ? el.value : null; } catch (e) { /* 忽略 */ }
  try { snap.selStart = el.selectionStart; snap.selEnd = el.selectionEnd; } catch (e) { /* 非文本控件无选区 */ }
  try {
    for (const a of el.attributes) if (a.name.indexOf('data-') === 0) snap.attrs[a.name] = a.value;
  } catch (e) { /* 忽略 */ }
  snap.path = domPath(el);
  return snap;
}

function restoreFocus(snap) {
  if (!snap) return;
  let el = null;
  if (snap.id) { try { el = document.getElementById(snap.id); } catch (e) { el = null; } }
  if (!el) {
    const keys = Object.keys(snap.attrs || {});
    if (keys.length) {
      const sel = snap.tag.toLowerCase() + keys.map((k) => `[${k}="${cssEsc(snap.attrs[k])}"]`).join('');
      try { el = document.querySelector(sel); } catch (e) { el = null; }
    }
  }
  if (!el) el = elByPath(snap.path);
  if (!el || !isEditingEl(el) || typeof el.focus !== 'function') return;
  try { el.focus({ preventScroll: true }); } catch (e) { try { el.focus(); } catch (err) { return; } }
  /* 只在「重建把内容弄丢了」时把文字补回去：新节点若是按 State 正常建的（值已正确），
     就以 State 为准，不去覆盖 —— 否则程序化改 State 后调用 render() 会被旧的输入值顶回去。 */
  if (snap.value && 'value' in el && el.value === '' && snap.value !== '') {
    el.value = snap.value;
    try { el.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) { /* 忽略 */ }
  }
  if (snap.selStart != null && snap.selEnd != null) {
    try { el.setSelectionRange(snap.selStart, snap.selEnd); } catch (e) { /* 忽略 */ }
  }
}

/* 分块渲染用的 IntersectionObserver：每次整页重绘前统一断开，避免旧节点的观察器残留 */
const OBS = [];
function render() {
  if (rendering) return;            /* 防重入：重绘过程中被再次触发（resize/focus 回调）时直接忽略 */
  const __t0 = (typeof performance !== 'undefined' ? performance.now() : Date.now());
  rendering = true;
  while (OBS.length) { try { OBS.pop().disconnect(); } catch (e) { /* ignore */ } }
  const focusSnap = captureFocus();
  const detailPrev = (() => { try { const d = $('#detailPane .scroll'); return d ? d.scrollTop : 0; } catch (e) { return 0; } })();
  try {
    renderTabs();
    const listPane = $('#listPane');
    const detailPane = $('#detailPane');
    const keep = listPane.querySelector('.scroll');
    if (keep) listScroll[State.tab] = keep.scrollTop;
    listPane.innerHTML = '';
    listPane.append(VIEWS[State.tab]());
    const sc = listPane.querySelector('.scroll');
    if (sc && listScroll[State.tab]) sc.scrollTop = listScroll[State.tab];

    const top = State.stack[State.stack.length - 1];
    detailPane.innerHTML = '';
    if (top) {
      detailPane.classList.add('open', 'has-content');
      /* 未知 type 只显示空态，不再整页抛错点不动 */
      const view = DETAILS[top.type];
      detailPane.append(typeof view === 'function' ? view(top) : notFound(String(top.type || '内容')));
      /* 从摘录弹层跳过来的资料：滚到那一段并高亮 */
      if (top.excAt) focusNoteExcerpt(detailPane, top.excAt);
    } else {
      detailPane.classList.remove('open', 'has-content');
      if (isWide()) {
        detailPane.append(h('div', { class: 'detail-placeholder' },
          h('span', { class: 'ico', html: I.box }), h('p', null, '选择左侧条目查看详情')));
      }
    }
    detailPane.hidden = !isWide() && !top;
  } finally {
    rendering = false;
  }
  /* topScroll：从已滚动的详情页下钻到新页面时回到顶部（银行股息分析 v9.12 起用，其它页面维持原行为） */
  const __topView = State.stack[State.stack.length - 1];
  if (detailPrev && !(__topView && __topView.topScroll)) {
    try { const d = $('#detailPane .scroll'); if (d) d.scrollTop = detailPrev; } catch (e) { /* 忽略 */ }
  }
  try { restoreFocus(focusSnap); } catch (e) { /* 焦点还回去失败不影响页面 */ }
  /* 真机量测入口：window.__perf.lastRenderMs / .renders / .nodes */
  if (typeof window !== 'undefined') {
    const ms = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - __t0;
    window.__perf = window.__perf || { renders: [] };
    window.__perf.lastRenderMs = ms;
    window.__perf.nodes = document.querySelectorAll('*').length;
    window.__perf.renders.push(ms);
    if (window.__perf.renders.length > 200) window.__perf.renders.shift();
  }
}

/* 从摘录弹层跳资料：按摘录在原文里的字符位置滚到那一段，并临时高亮。
   位置来自弹层里核对过的 offset（数据侧已保证 char_start/char_end 与原文一致），
   找不到文本节点就安静地停在顶部，不报错。 */
function focusNoteExcerpt(root, at) {
  if (!at || typeof at.start !== 'number' || !isFinite(at.start)) return;
  requestAnimationFrame(() => {
    const box = root.querySelector('.note-body');
    if (!box) return;
    const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT, null);
    let acc = 0, node = null, hit = null, local = 0;
    while ((node = walker.nextNode())) {
      const L = node.nodeValue ? node.nodeValue.length : 0;
      if (acc + L > at.start) { hit = node; local = at.start - acc; break; }
      acc += L;
    }
    if (!hit) return;
    const end = Math.min(hit.nodeValue.length, local + Math.max(1, at.len || 1));
    const range = document.createRange();
    try { range.setStart(hit, local); range.setEnd(hit, end); } catch (e) { return; }
    const mk = document.createElement('mark');
    mk.className = 'note-hl';
    try { range.surroundContents(mk); } catch (e) { /* 跨元素时只滚动不包裹 */ }
    const scroller = root.querySelector('.scroll');
    const target = (mk.parentElement ? mk : hit.parentElement) || box;
    const rect = target.getBoundingClientRect();
    if (scroller && scroller.scrollHeight > scroller.clientHeight) {
      const srect = scroller.getBoundingClientRect();
      scroller.scrollTop += rect.top - srect.top - Math.max(80, srect.height * 0.3);
    } else if (typeof target.scrollIntoView === 'function') {
      try { target.scrollIntoView({ block: 'center', behavior: 'auto' }); } catch (e) { /* 忽略 */ }
    }
  });
}

/* 滚动联动导航栏 */
function wireNav(scrollEl) {
  const nav = scrollEl.parentElement.querySelector('.navbar');
  if (!nav) return;
  const onScroll = () => nav.classList.toggle('compact', scrollEl.scrollTop > 26);
  scrollEl.addEventListener('scroll', onScroll, { passive: true });
  onScroll();
}

/* ------------------------------------------------------------ 趋势核心（v9.2）
   concepts.rally_* 与 thsIndex[].trend 都是「最近一次合格上涨区间」的口径：
   区间涨幅 > 20% 且区间内收盘从未跌破 MA20；区间已结束的会带「已结束 N 个交易日」。 */
function rd(s) {           /* 20260407 → 04-07 / 20260407 跨年时带年份/2026-04-07 */
  if (!s) return '—';
  const t = String(s);
  if (t.length !== 8) return t;
  return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}`;
}
function rallyText(c) {
  if (!c || c.core_rule !== 'trend_top') return null;
  const gain = c.rally_gain != null ? Number(c.rally_gain) : null;
  const days = c.rally_days != null ? Number(c.rally_days) : null;
  const active = Number(c.rally_active) === 1;
  const span = `${rd(c.rally_start)}~${rd(c.rally_end)}`;
  if (active) return { active: true, text: `上涨区间 +${(gain * 100).toFixed(1)}%（${days} 个交易日）`, span };
  return {
    active: false,
    text: `历史上涨区间 ${span}（+${(gain * 100).toFixed(1)}%，已结束 ${c.rally_ended_days_ago} 个交易日）`,
    span,
  };
}
function coreNoneText(c) {
  if (!c) return '当前不在符合条件的上涨区间，无核心标记';
  if (c.core_rule === 'none' || c.core_rule == null) {
    if (c.clid == null && c.ext && c.ext.clid == null) return '该概念没有板块指数，无法判定上涨区间，无核心标记';
    return '近 3 年没有符合条件的上涨区间（涨幅 > 20% 且未跌破 MA20），无核心标记';
  }
  return null;
}
function rallyHead(c) {
  const t = rallyText(c);
  const tr = IX.trendByCid.get(c.id) || [];
  if (t) {
    return h('div', { class: `rally-line ${t.active ? 'on' : 'past'}` },
      h('span', { class: 'rl-main' }, t.text),
      h('span', { class: 'rl-sub' }, `· 核心 ${tr.length} 只`));
  }
  const none = coreNoneText(c);
  return none ? h('div', { class: 'rally-line off' }, h('span', { class: 'rl-main' }, none)) : null;
}
/* 行情可核：区间起止收盘价（前复权）都在 kernel 里，不联网 */
function rallyAuditSheet(c, x) {
  const t = rallyText(c);
  const p0 = x.p0 != null ? num(x.p0) : '—';
  const p1 = x.p1 != null ? num(x.p1) : '—';
  const rows = [
    infoRow('概念', c.name),
    infoRow('区间', t ? t.span : '—', false, true),
    infoRow('区间涨幅（概念）', c.rally_gain != null ? `+${(Number(c.rally_gain) * 100).toFixed(2)}%` : '—', false, true),
    infoRow(`${rd(c.rally_start)} 收盘`, p0, false, true),
    infoRow(`${rd(c.rally_end)} 收盘`, p1, false, true),
    infoRow('个股区间涨幅', x.gain != null ? `+${(Number(x.gain) * 100).toFixed(2)}%` : '—', false, true),
    infoRow('排名', `第 ${x.rank} 名`),
  ];
  sheet({
    title: `${stockName(x.code)} · 行情可核`,
    body: h('div', null, group('区间核对', rows),
      h('div', { class: 'hint', style: { padding: '0 16px 12px' } },
        '价格为前复权收盘价，口径与同花顺板块指数日线 /01/ 一致；区间内如发生除权除息，该股会被从排名剔除（adj_needed）。')),
    plain: true, submitLabel: '关闭', hideCancel: true,
  });
}

/* 个股页的核心标记：属于某概念的趋势核心时给「核心」徽标与区间（按名次排序，不再显式写 #n） */
function coreLineOf(code) {
  const list = (IX.coreByCode.get(code) || []).slice().sort((a, b) => a.rank - b.rank).slice(0, 3);
  if (!list.length) return null;
  return h('div', { class: 'core-line' }, list.map((m) => {
    const c = getConcept(m.cid);
    if (!c) return null;
    const t = rallyText(c);
    return h('div', { class: 'cl-item', role: 'button', tabindex: '0',
      onClick: () => push({ type: 'concept', id: c.id }) },
      h('span', { class: 'badge trend' }, '核心'),
      h('span', { class: 'cl-text' }, `${esc(c.name)} · 区间 +${(Number(m.gain) * 100).toFixed(1)}%（${t ? t.span : '—'}）`));
  }).filter(Boolean));
}

/* ============================================================ 机会推荐（v9.6）
   数据契约：docs.json 新增 rec 键 {meta, market_env, trends, items, evidence, tracking}；
   老包无 rec 键 → DB.rec 为 null，整页走空态，不报错。 */
const REC_DIM_LABEL = {
  industry_trend: '产业趋势', policy_catalyst: '政策催化', company_linkage: '公司联动',
  price_volume: '量价表现', capital_attention: '资金关注', valuation_risk: '估值与风险',
};
const REC_KIND_LABEL = {
  concept: '推荐概念', sector: '行业板块', stock: '推荐股票', watch: '观察名单', risk: '风险名单',
};
/* 批次运行状态来自后端，页面上翻成人话；不认识的仍原样显示，不吞信息 */
const REC_RUN_STATUS = { ok: '已完成', empty: '已完成（无推荐）', partial: '部分完成', failed: '失败' };
/* v9.8 跟踪状态机：到期按交易日推算；终态不被重复计算覆盖；缺收益不填 0 */
const TRACK_STATE = {
  due: '未到期', completed: '已完成', missing_quote: '缺行情',
  suspended: '停牌', delisted: '退市', invalid: '无效', unknown: '未识别',
};
/* 老包只有 logic_status 中文、新包有 state 机器码：两套都认，未识别不直出内部键 */
const TRACK_STATE_ZH = {
  '未到期': 'due', '待观察': 'due', '已完成': 'completed', '完成': 'completed',
  '已兑现': 'completed', '未兑现': 'completed', '缺行情': 'missing_quote',
  '停牌': 'suspended', '退市': 'delisted', '无效': 'invalid',
};
const trackStateOf = (t) => {
  const v = (t && (t.state || t.logic_status)) || '';
  if (TRACK_STATE[v]) return v;
  return TRACK_STATE_ZH[v] || 'unknown';
};
const TRACK_TERMINAL = ['completed', 'missing_quote', 'suspended', 'delisted', 'invalid'];
/* v9.8 原始资料采集八态：已写入 raw_items ≠ 已取得正文 */
const FETCH_STATE = {
  link_only: '仅链接', metadata_only: '仅元数据', fetched_html: '已取 HTML',
  fetched_pdf: '已取 PDF', extracted_text: '已提取正文', parse_failed: '解析失败',
  access_restricted: '访问受限', dead_link: '链接失效',
};
/* 详情页徽标：状态优先于品种，避免观察/风险条目被标成「推荐股票」 */
function recItemBadge(it) {
  if (it.status === 'watch') return REC_KIND_LABEL.watch;
  if (it.status === 'risk') return REC_KIND_LABEL.risk;
  return REC_KIND_LABEL[it.kind] || it.kind || '—';
}
const REC_SECTION_EMPTY = {
  concept: '今日暂无符合标准的推荐概念',
  sector: '今日暂无符合标准的行业板块',
  stock: '今日暂无符合标准的推荐股票',
  watch: '今日暂无列入观察名单的标的',
  risk: '今日暂无列入风险名单的标的',
};

function normalizeRec(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const meta = raw.meta && typeof raw.meta === 'object' ? raw.meta : {};
  const items = Array.isArray(raw.items) ? raw.items.filter((x) => x && x.id != null) : [];
  const evidence = Array.isArray(raw.evidence) ? raw.evidence.filter((x) => x && x.id != null) : [];
  const tracking = Array.isArray(raw.tracking) ? raw.tracking.filter((x) => x && x.id != null) : [];
  const evidenceByItem = new Map();
  for (const e of evidence) {
    const arr = evidenceByItem.get(e.item_id) || [];
    arr.push(e);
    evidenceByItem.set(e.item_id, arr);
  }
  const trackingByItem = new Map();
  for (const t of tracking) {
    const arr = trackingByItem.get(t.item_id) || [];
    arr.push(t);
    trackingByItem.set(t.item_id, arr);
  }
  return {
    meta,
    market_env: raw.market_env && typeof raw.market_env === 'object' ? raw.market_env : null,
    trends: Array.isArray(raw.trends) ? raw.trends : [],
    items, evidence, tracking,
    evidenceByItem, trackingByItem,
    data_quality: raw.data_quality && typeof raw.data_quality === 'object' ? raw.data_quality : null,
  };
}

const REC_PAGE_FIRST = 60;
const REC_PAGE_STEP = 30;

/* 长列表分块：首屏 60 行，其余点「继续加载（还有 N 条）」追加，写法参考 groupOrPaged / chunkCard */
function recPagedGroup(title, count, make) {
  const n = Number(count) || 0;
  if (!n) return h('div', { style: { display: 'none' } });
  const card = h('div', { class: 'card' });
  let shown = Math.min(REC_PAGE_FIRST, n);
  for (let i = 0; i < shown; i++) card.append(make(i));
  let btn = null;
  const renderBtn = () => {
    if (btn) { btn.remove(); btn = null; }
    const rest = n - shown;
    if (rest > 0) {
      btn = h('button', { class: 'btn small block paged-more', onClick: () => {
        const end = Math.min(n, shown + REC_PAGE_STEP);
        const frag = document.createDocumentFragment();
        for (let i = shown; i < end; i++) frag.append(make(i));
        card.append(frag);
        shown = end;
        renderBtn();
      } }, `继续加载（还有 ${rest} 条）`);
      card.append(btn);
    }
  };
  renderBtn();
  return h('div', { class: 'group' },
    title ? h('div', { class: 'group-head' }, h('span', null, title)) : null, card);
}

/* 空节：明确空态文案，不留白、不拿别的节凑 */
function recEmptyGroup(title, text) {
  return h('div', { class: 'group' },
    h('div', { class: 'group-head' }, h('span', null, title)),
    h('div', { class: 'card' }, h('div', { class: 'empty', style: { padding: '28px 20px' } },
      h('h3', null, text))));
}

function recReviewBadge(status) {
  return status === 'approved'
    ? h('span', { class: 'badge accent' }, '已审')
    : h('span', { class: 'badge warn' }, '待确认');
}

function recItemRow(it) {
  const conf = it.confidence != null && !isNaN(Number(it.confidence))
    ? h('span', { class: 't3' }, `完整度 ${Math.round(Number(it.confidence) * 100)}%`) : null;
  return row({
    title: `${esc(it.name || '未命名')}${it.ref_id ? ` <span class="code">${esc(String(it.ref_id))}</span>` : ''}`,
    sub: it.thesis || '',
    right: h('span', { class: 'row-meta' },
      h('span', { class: 'badge accent' }, it.score_total != null ? Number(it.score_total).toFixed(1) : '—'),
      recReviewBadge(it.review_status), conf),
    onClick: () => push({ type: 'recItem', id: it.id }),
  });
}

/* 分节只认 status：recommended 才进推荐三节，watch / risk 各归各节。
   v9.6 事故：这里曾只按 kind 过滤，没通过门槛的 watch/risk 条目全被当成「推荐」列出来。
   review_status=pending 只是审核徽标，不参与状态分节。 */
function recItemsSection(rec, bucket, title) {
  const pool = (rec.items || []).filter((x) => (bucket === 'watch' || bucket === 'risk')
    ? x.status === bucket
    : (x.status === 'recommended' && x.kind === bucket));
  if (!pool.length) return recEmptyGroup(title, REC_SECTION_EMPTY[bucket] || '今日暂无符合标准的推荐');
  pool.sort((a, b) => (Number(b.score_total) || 0) - (Number(a.score_total) || 0));
  return recPagedGroup(title, pool.length, (i) => recItemRow(pool[i]));
}

function recMarketSection(rec) {
  const me = rec.market_env;
  if (!me) return recEmptyGroup('市场环境', '本次运行未提供市场环境数据');
  const basis = Array.isArray(me.basis) ? me.basis : [];
  /* 折叠时的摘要行：一眼看到结论，点开才看指数明细 */
  const summary = [me.state || '—', me.risk_level ? `风险${me.risk_level}` : '', me.data_cutoff || '']
    .filter(Boolean).join(' · ');
  return recFold('market', '市场环境', summary, () => {
    const body = h('div');
    [infoRow('市场状态', me.state || '—'),
      me.state_note ? infoRow('判定依据', me.state_note, true) : null,
      infoRow('风险等级', me.risk_level || '—'),
      me.risk_note ? infoRow('风险依据', me.risk_note, true) : null,
      infoRow('数据截止', me.data_cutoff || '—')].filter(Boolean).forEach((r) => body.append(r));
    const M = me.metrics || {};
    if (basis.length) {
      body.append(h('div', { class: 'fold-cap' }, '指数与量能'));
      basis.forEach((b) => body.append(h('div', { class: 'row kvrow multi' },
        h('span', { class: 'kvk' }, b.label || '依据'),
        h('span', { class: 'kvv' }, [b.value, b.note].filter(Boolean).join(' · ')))));
    } else {
      const METRICS = [
        ['advancers', '上涨家数'], ['decliners', '下跌家数'], ['flat', '平盘家数'],
        ['limit_up', '涨停家数'], ['limit_down', '跌停家数'],
        ['amount_yi', '成交额（亿元）'], ['breadth', '涨跌广度'], ['avg_turnover', '平均换手率（%）'],
      ];
      METRICS.forEach(([k, label]) => { if (M[k] != null && M[k] !== '') body.append(infoRow(label, String(M[k]))); });
    }
    if (M.quotes != null || M.avg_turnover != null) {
      body.append(infoRow('样本', [
        M.quotes != null ? `${M.quotes} 只个股有当日行情` : '',
        M.avg_turnover != null ? `平均换手 ${M.avg_turnover}%` : '',
      ].filter(Boolean).join(' · ')));
    }
    return body;
  });
}

function recTrendsSection(rec) {
  const list = rec.trends || [];
  if (!list.length) return recEmptyGroup('今日重点产业趋势', '今日暂无重点产业趋势');
  return group('今日重点产业趋势', list.map((t, i) => {
    /* 证据数是导出包的 hits（命中条数）；老包只有 evidence_ids 数组时再退回数组长度 */
    const n = t.hits != null ? Number(t.hits)
      : (Array.isArray(t.evidence_ids) ? t.evidence_ids.length : 0);
    return row({
      title: t.title || '未命名趋势',
      sub: [
        t.source ? `来源：${t.source}` : '',
        t.sustainability ? `持续性：${t.sustainability}` : '',
        t.impact_path ? `影响路径：${t.impact_path}` : '',
      ].filter(Boolean).join(' · '),
      right: h('span', { class: 'row-meta' },
        h('span', { class: 't3' }, `${n} 条证据`)),
      /* v9.10：趋势行原先没有 onClick，点不开；按 id 定位（老包无 id 时退回下标） */
      onClick: () => push({ type: 'recTrend', id: t.id != null ? t.id : `i${i}` }),
    });
  }));
}

function recDqSection(rec) {
  const title = '数据质量报告';
  const dq = rec.data_quality;
  if (!dq) return recEmptyGroup(title, '本次运行未提供数据质量明细');
  const asList = (v) => (Array.isArray(v) ? v.filter((x) => x != null && x !== '') : (v == null || v === '' ? [] : [v]));
  const asText = (v) => {
    if (Array.isArray(v)) return v.map((x) => ((x && typeof x === 'object') ? JSON.stringify(x) : String(x))).join('；');
    if (v && typeof v === 'object') return Object.entries(v).map(([k, vv]) => `${k}: ${vv}`).join('；');
    return String(v);
  };
  const gaps = [...asList(dq.missing || dq.missing_items), ...asList(dq.anomalies || dq.issues)];
  const unver = asList(dq.unverified || dq.unverified_sources);
  const knownGaps = asList(dq.known_gaps);
  const summary = [dq.cutoff || dq.data_cutoff || '', gaps.length ? `缺口 ${gaps.length} 项` : '无缺口']
    .filter(Boolean).join(' · ');
  return recFold('dq', title, summary, () => {
    const body = h('div');
    const asOf = dq.as_of && typeof dq.as_of === 'object' ? dq.as_of : {};
    const fresh = dq.freshness && typeof dq.freshness === 'object' ? dq.freshness : {};
    const sample = dq.sample && typeof dq.sample === 'object' ? dq.sample : {};
    const head = [infoRow('数据截止', dq.cutoff || dq.data_cutoff || '—')];
    /* 行情时效：评分用的量价来自日线缓存，成交额/换手/估值用的是当日快照，两者可能差一天 */
    if (asOf.quotes) {
      const barDays = asOf.bars && typeof asOf.bars === 'object'
        ? Object.keys(asOf.bars).sort() : [];
      const lastBar = barDays.length ? barDays[barDays.length - 1] : '';
      head.push(infoRow('行情时效', [
        `快照 ${asOf.quotes}`,
        lastBar ? `量价缓存 ${lastBar}${lastBar !== asOf.quotes ? '（落后 1 个交易日）' : ''}` : '',
      ].filter(Boolean).join(' · '), true));
    }
    if (sample.quotes != null || sample.reports != null) {
      head.push(infoRow('覆盖样本', [
        sample.quotes != null ? `个股 ${nfmt(sample.quotes)}` : '',
        sample.reports != null ? `研报 ${nfmt(sample.reports)}` : '',
        sample.events != null ? `事件 ${nfmt(sample.events)}` : '',
        sample.notes != null ? `资料 ${nfmt(sample.notes)}` : '',
      ].filter(Boolean).join(' · '), true));
    }
    if (fresh.reports_latest || fresh.notes_latest) {
      head.push(infoRow('资料新鲜度', [
        fresh.reports_latest ? `最新研报 ${fresh.reports_latest}` : '',
        fresh.notes_latest ? `最新资料 ${String(fresh.notes_latest).slice(0, 10)}` : '',
        fresh.events_latest ? `最新事件 ${String(fresh.events_latest).slice(0, 10)}` : '',
      ].filter(Boolean).join(' · '), true));
    }
    /* v9.7 补充数据源覆盖：财务指标 / 股息率 / 行业分类 / 主营构成 / PE 清洗口径 */
    const sup = dq.supplement && typeof dq.supplement === 'object' ? dq.supplement : null;
    if (sup) {
      const qn = Number(sup.quotes) || 0;
      const pct = (n) => (qn ? `${n} / ${qn}` : String(n));
      head.push(infoRow('补充数据覆盖', [
        `财务指标 ${sup.financials_stocks != null ? pct(sup.financials_stocks) : '—'} 只`,
        `股息率 ${sup.dividend_yield_covered != null ? pct(sup.dividend_yield_covered) : '—'} 只`,
        `行业归属 ${sup.stock_industries_stocks != null ? pct(sup.stock_industries_stocks) : '—'} 只`,
        `主营构成 ${sup.company_business_stocks != null ? pct(sup.company_business_stocks) : '—'} 只`,
        `行业 ${sup.industries != null ? sup.industries : '—'} 个`,
      ].join(' · '), true));
      if (sup.pe_loss != null || sup.pe_outlier != null) {
        head.push(infoRow('估值清洗', `亏损置空 ${sup.pe_loss || 0} 只 · PE>300 离群 ${sup.pe_outlier || 0} 只`, true));
      }
    }
    head.push(infoRow('覆盖范围', dq.scope || dq.data_range || '—', true));
    /* 可信度优先用结构化明细（A/B 条数 + 无原文链接条数），老包退回字符串 */
    const credD = dq.credibility_detail && typeof dq.credibility_detail === 'object' ? dq.credibility_detail : null;
    if (credD) {
      const g = credD.grades || {};
      head.push(infoRow('证据来源可信度', [
        Object.keys(g).sort().map((k) => `${k} 级 ${g[k]} 条`).join('、'),
        credD.no_url != null ? `${credD.no_url} 条无原文链接` : '',
      ].filter(Boolean).join(' · '), true));
    } else {
      const cred = dq.credibility || dq.credibility_distribution;
      if (cred) head.push(infoRow('证据来源可信度', asText(cred), true));
    }
    if (dq.limits && typeof dq.limits === 'object') {
      const LIM_LABEL = { max_concepts: '概念', max_sectors: '板块', max_stocks: '股票', max_watch: '观察', max_risk: '风险' };
      const limText = Object.entries(dq.limits)
        .filter(([k]) => LIM_LABEL[k])
        .map(([k, v]) => `${LIM_LABEL[k]} ${v}`).join(' · ');
      if (limText) head.push(infoRow('单节上限', limText));
    }
    head.forEach((r) => body.append(r));
    const section = (cap, list) => {
      if (!list.length) return;
      body.append(h('div', { class: 'fold-cap' }, `${cap} · ${list.length}`));
      body.append(h('ul', { class: 'dq-list' }, list.map((t) => h('li', null, String(t)))));
    };
    section('缺口与异常', gaps);
    /* 各节是否因上限被截：只列真被截的，没截就不出现（旧版「超限截断 12 条」无法复现，已废） */
    const caps = asList(dq.section_caps).filter((x) => x && typeof x === 'object');
    if (caps.length) {
      body.append(h('div', { class: 'fold-cap' }, `按上限截断 · ${caps.length} 节`));
      body.append(h('ul', { class: 'dq-list' }, caps.map((c) => h('li', null,
        `${c.section || '—'} 上限 ${c.cap} 条，入选 ${c.kept} 条，舍 ${c.dropped} 条`))));
    }
    /* 缺失维度只报受影响的条目，避免「整批都缺政策维度」的误读 */
    const dmScope = asList(dq.missing_dims_scope).filter((x) => x && typeof x === 'object');
    if (dmScope.length) {
      body.append(h('div', { class: 'fold-cap' }, '维度缺失范围'));
      body.append(h('ul', { class: 'dq-list' }, dmScope.map((x) => h('li', null,
        `${REC_DIM_LABEL[x.dim] || x.dim} 缺 ${x.count} 条${(x.names && x.names.length) ? '（' + x.names.slice(0, 4).join('、') + (x.count > 4 ? ' 等' : '') + '）' : ''}`))));
    }
    section('未核验项', unver);
    section('已知限制', knownGaps);
    /* 后端以后新增的字段不认识也不要吞：原样摊开，至少不丢信息 */
    const known = new Set(['scope', 'data_range', 'cutoff', 'data_cutoff', 'missing', 'missing_items',
      'anomalies', 'issues', 'credibility', 'credibility_distribution', 'credibility_detail',
      'unverified', 'unverified_sources', 'known_gaps', 'limits',
      'as_of', 'sample', 'freshness', 'section_caps', 'missing_dims_scope']);
    const rest = Object.keys(dq).filter((k) => !known.has(k));
    if (rest.length) {
      body.append(h('div', { class: 'fold-cap' }, '其他'));
      rest.forEach((k) => body.append(infoRow(k, asText(dq[k]), true)));
    }
    return body;
  });
}

function recTrackingRow(rec, t) {
  const it = rec.items.find((x) => String(x.id) === String(t.item_id));
  const name = it ? it.name : `条目 ${t.item_id}`;
  const st = trackStateOf(t);
  const stLabel = TRACK_STATE[st] || TRACK_STATE.unknown;
  /* 是否展示收益只看有没有数：老批次没有 state、但已有收益的仍要显示 */
  const settled = (t.ret_abs != null) || st === 'completed';
  return row({
    title: esc(name),
    sub: [
      t.as_of_date || '',
      t.horizon_days != null ? `${t.horizon_days} 日` : '',
      stLabel ? `状态：${stLabel}` : '',
      t.due_date ? `到期（交易日）：${t.due_date}` : '',
      t.logic_status ? `逻辑：${t.logic_status}` : '',
      t.fail_reason ? `失败原因：${t.fail_reason}` : '',
      t.data_quality ? `来源质量：${t.data_quality}` : '',
      t.score_reasonable ? `评分是否合理：${t.score_reasonable}` : '',
    ].filter(Boolean).join(' · '),
    right: h('span', { class: 'row-meta' },
      settled
        ? [
          h('span', { class: 't3' }, `绝对 ${pctText(t.ret_abs)}`),
          h('span', { class: 't3' }, `超额 ${pctText(t.ret_rel)}`),
          h('span', { class: 't3' }, `最大回撤 ${pctText(t.max_drawdown)}`),
        ]
        /* 未到期/缺行情/停牌/退市/无效：一律不显示收益数字，缺收益不填 0 */
        : h('span', { class: 't3' }, `${stLabel} · 不计收益`)),
  });
}

function recTrackingSection(rec) {
  const list = rec.tracking || [];
  const panel = (rec.meta && rec.meta.tracking_panel) || null;
  const wrap = h('div');
  if (panel) {
    const rows = [
      infoRow('样本数', `${panel.total ?? '—'} 条（已完成 ${panel.completed ?? 0}）`),
      infoRow('完成率', panel.completion_rate != null ? pct(panel.completion_rate) : '—'),
      infoRow('时间跨度', [panel.span_start, panel.span_end].filter(Boolean).join(' ~ ') || '—'),
    ];
    const byH = panel.by_horizon || {};
    Object.keys(byH).forEach((hz) => {
      const m = byH[hz] || {};
      rows.push(infoRow(`T+${hz}`, Object.entries(m)
        .map(([k, v]) => `${TRACK_STATE[k] || TRACK_STATE.unknown} ${v}`).join(' · '), true));
    });
    rows.push(infoRow('口径', panel.note || '', true));
    wrap.append(group('跟踪面板', rows));
  }
  if (!list.length) {
    wrap.append(recEmptyGroup('历史推荐跟踪', '暂无历史推荐跟踪记录'));
    return wrap;
  }
  wrap.append(recPagedGroup('历史推荐跟踪', list.length, (i) => recTrackingRow(rec, list[i])));
  return wrap;
}

function recBatchInfoGroup(meta) {
  /* v9.7：批次信息从页面最上方挪到最底部，默认折叠；免责声明一起收进来，不再压首屏 */
  const summary = [meta.version != null ? `v${meta.version}` : '',
    meta.scoring_version || '', meta.weights_status || ''].filter(Boolean).join(' · ');
  return recFold('batch', '批次信息与免责声明', summary, () => {
    const rows = [
      infoRow('批次日期', meta.run_date || '—'),
      infoRow('批次版本', meta.version != null ? `v${meta.version}` : '—'),
      infoRow('评分版本', meta.scoring_version || '—'),
      infoRow('权重状态', meta.weights_status || '—'),
      infoRow('数据截止', meta.data_cutoff || '—'),
      infoRow('运行状态', (REC_RUN_STATUS[meta.status] || meta.status || '—')),
      infoRow('配置哈希', meta.config_hash || '—', false, true),
      infoRow('数据结构', meta.db_schema_version != null ? `v${meta.db_schema_version}（${meta.db_schema_manifest_hash || '—'}）` : '—'),
      infoRow('数据新鲜度', (meta.run_date ? `行情/指数截至 ${meta.run_date}` : '—')
        + (meta.data_cutoff ? ` · 截止 ${meta.data_cutoff}` : '')
        + (meta.status === 'ok' ? ' · 同步落地正常' : ` · 状态 ${meta.status || '—'}`), true),
    ];
    /* 行情字段级质量（schema 16）：单源可展示但必须显著标注，不把单源当双源 */
    const q = meta.quote_quality;
    if (q) {
      const fs = q.fields_status || {};
      rows.push(infoRow('行情质量', q.run_date + ' · 单源 ' + (q.n_single ?? 0) + ' · 双源核验 ' + (q.n_verified ?? 0)
        + ' · 冲突 ' + (q.n_conflict ?? 0) + ' · 缺失 ' + (q.n_missing ?? 0) + ' · 过期 ' + (q.n_stale ?? 0), true));
      rows.push(infoRow('行情观察', q.note || `连续观察 ${q.days_observed ?? 0}/5 个交易日`, true));
      if (fs && Object.keys(fs).length) {
        rows.push(infoRow('字段状态', Object.entries(fs).map(([k, v]) => `${k} ${v}`).join(' · '), true));
      }
    }
    /* v9.8 行情随机抽检：抽检一致不等于 verified，verified 仍为 0 */
    const sc = meta.spot_check;
    if (sc) {
      rows.push(infoRow('行情抽检',
        `${sc.check_date || sc.run_date} · 抽检 ${sc.n_codes ?? '—'} 只 / ${sc.n_fields ?? '—'} 字段`
        + ` · 一致 ${sc.n_match ?? 0} · 不一致 ${sc.n_mismatch ?? 0} · 超容差 ${sc.n_out_of_tol ?? 0}`
        + ` · 参考页不可达 ${sc.n_ref_unavailable ?? 0}`, true));
      rows.push(infoRow('抽检一致率',
        (sc.agreement_rate != null ? pct(sc.agreement_rate) : '—')
        + ` · 覆盖率 ${sc.coverage != null ? pct(sc.coverage) : '—'}`
        + ' · 抽检一致不等于字段级 verified；verified 只来自独立双源逐字段核验', true));
    }
    /* v9.8 原始资料层：已写入 ≠ 已取得正文 */
    const rl = meta.raw_layer;
    if (rl) {
      rows.push(infoRow('原始资料', `${rl.total} 条 · 已取得正文 ${rl.with_body} 条`
        + `（${rl.body_rate != null ? pct(rl.body_rate) : '—'}）`, true));
      Object.keys(rl.by_kind || {}).forEach((k) => {
        const m = rl.by_kind[k] || {};
        rows.push(infoRow(`· ${k}`, Object.entries(m)
          .map(([s, n]) => `${FETCH_STATE[s] || s} ${n}`).join(' · '), true));
      });
    }
    /* v9.8 DQ 台账：默认待评估，系统不自动批准风险 */
    const dqL = meta.dq_ledger;
    if (dqL) {
      rows.push(infoRow('DQ 台账', `${dqL.total} 条 · `
        + Object.entries(dqL.by_status || {}).map(([k, v]) => `${k} ${v}`).join(' · '), true));
      rows.push(infoRow('DQ 口径', dqL.policy || '', true));
    }
    /* v9.8 股息率：只计已实施现金分红，未达标不进评分 */
    const dv = meta.dividend;
    if (dv) {
      rows.push(infoRow('股息率', `事件 ${dv.events ?? '—'} 笔 · `
        + Object.entries(dv.by_status || {}).map(([k, v]) => `${k} ${v}`).join(' · ')
        + ` · 空值 ${dv.null_yield ?? 0}（资料缺失必须 NULL，确认无分红才可为 0）`, true));
    }
    /* 为什么和上次不同：只比同一天的上一版批次，跨 scoring_version 不做分数比较 */
    const _rs = (Array.isArray(meta.runs) ? meta.runs : []).filter((r) => r.run_date === meta.run_date);
    if (_rs.length > 1) {
      const prev = _rs.find((r) => Number(r.id) !== Number(meta.latest_run_id)) || _rs[1];
      const c = meta.counts || {};
      rows.push(infoRow('与上一版差异',
        `本版 v${meta.version}（评分 ${meta.scoring_version}）：推荐 ${c.stock || 0}/${c.concept || 0}/${c.sector || 0}、观察 ${c.watch || 0}、风险 ${c.risk || 0}`
        + ` · 上一版 v${prev.version || '—'} 共 ${prev.items ?? '—'} 条；跨评分版本不比较原始分数`, true));
    }
    if (meta.weights && typeof meta.weights === 'object') {
      const wText = Object.entries(meta.weights)
        .map(([k, v]) => `${REC_DIM_LABEL[k] || k} ${pct(v)}`).join(' · ');
      if (wText) rows.push(infoRow('评分权重', wText, true));
    }
    const body = h('div', null, rows);
    body.append(h('div', { class: 'fold-cap' }, '免责声明'));
    body.append(h('div', { class: 'legal' },
      h('p', null, meta.disclaimer || '评分不是上涨概率，不构成投资建议；概念关联不等于公司实际受益。')));
    return body;
  });
}

/* ------------------------------------------------------------ 列表视图 */
const VIEWS = {};

/* 概念列表 */
VIEWS.concepts = () => {
  const f = State.filters.concepts;
  const cats = ['all', '概念', '题材', '行业', '产业链', '技术', '政策', '其他'];
  const all = [...DB.concepts.values()];
  const countOf = (c) => {
    const e = IX.thsByCid.get(c.id);
    return Math.max(linksOfCid(c.id).length, e ? (e.n || 0) : 0);
  };
  const wrap = h('div', { class: 'pane-inner' });
  const results = h('div');
  const paint = () => {
    const kw = f.kw.toLowerCase();
    let list = all.filter((c) => (f.cat === 'all' || c.category === f.cat) && (!kw || matchConcept(c, kw)));
    list.sort((a, b) => (b.heat || 0) - (a.heat || 0) || countOf(b) - countOf(a) || a.name.localeCompare(b.name, 'zh'));
    results.innerHTML = '';
    if (!list.length) {
      results.append(emptyState(kw ? '没有匹配的概念' : '还没有概念', '',
        { label: '新增概念', onClick: () => editConcept() }));
      return;
    }
    results.append(groupOrPaged(null, list.map((c) => row({
      title: hl(c.name, f.kw),
      sub: `${c.category || '概念'}${c.alias ? ' · ' + esc(c.alias) : ''}`,
      right: h('span', { class: 'row-meta' }, h('span', { class: 't3' }, countOf(c) ? `${countOf(c)} 只` : '关联不足')),
      onClick: () => push({ type: 'concept', id: c.id }),
    }))));
  };
  const sb = searchField('搜索概念、别名、关键词', (v) => { f.kw = v; paint(); }, f.kw, 'conceptsInput');
  const scroll = h('div', { class: 'scroll' }, h('div', { class: 'content' },
    sb.el,
    h('div', { class: 'segbar' }, seg(cats.map((c) => ({ value: c, label: c === 'all' ? '全部' : c })), f.cat, (v) => { f.cat = v; render(); })),
    results));
  wrap.append(navbar({
    title: '概念', large: '概念',
    subtitle: `${all.length} 个概念 · ${DB.meta.counts?.links_ths || DB.links.filter((l) => l.is_active !== 0).length} 条成分股关联`,
    right: { icon: 'plus', label: '新增', onClick: () => editConcept() },
  }), scroll);
  paint();
  wireNav(scroll);
  return wrap;
};

/* 指数概览（v8.1）：原「行情」页那块并入股票页顶部。
   紧凑两列、按实际条数渲染（缺的不补格）；可折叠，折叠状态随设置落盘；
   点开用弹层看开高低收 / 成交量 / 成交额，不新开页面。 */
function indexSheet(x) {
  const body = h('div', null,
    group('行情明细', [
      infoRow('日期', x.date),
      infoRow('代码', x.code, false, true),
      infoRow('开 / 高 / 低', [x.open, x.high, x.low].map((v) => (v != null ? num(v) : '—')).join(' / '), false, true),
      infoRow('收盘', x.close != null ? num(x.close) : '—', false, true),
      infoRow('涨跌幅', pctText(x.pct)),
      infoRow('成交量', x.volume != null ? num(x.volume, 0) + ' 手' : '—'),
      infoRow('成交额', moneyText(x.amount)),
    ]));
  sheet({ title: x.name || x.code, body, plain: true, submitLabel: '关闭', hideCancel: true });
}
function indexStrip() {
  const m = DB.market;
  const list = m && m.indexList && m.indexList.length ? m.indexList : [];
  if (!list.length) return null;                 /* 没有指数数据就不占位，避免留空档 */
  const date = list[0].date || (m.indexDates || [])[Math.max(0, (m.indexDates || []).length - 1)] || '';
  const expanded = !!State.settings.idxExpanded;
  /* 默认的两格：上证指数 + 深证成指；缺哪个就按原始顺序补，绝不凑格 */
  const pick = [];
  for (const nm of ['上证指数', '深证成指']) {
    const hit = list.find((x) => (x.name || '').indexOf(nm) >= 0);
    if (hit && pick.indexOf(hit) < 0) pick.push(hit);
  }
  for (const x of list) { if (pick.length >= 2) break; if (pick.indexOf(x) < 0) pick.push(x); }
  const shown = expanded ? list : pick.slice(0, 2);
  const head = h('div', { class: 'group-head' },
    h('span', null, `指数 · ${date}`),
    h('button', { class: 'more', onClick: () => {
      State.settings.idxExpanded = !State.settings.idxExpanded;
      Store.set('settings', State.settings);
      render();
    } }, expanded ? '收起' : `展开全部 ${list.length} 个`));
  const wrap = h('div', { class: 'group idx-group' }, head);
  wrap.append(h('div', { class: `idx-grid ${expanded ? 'idx-grid-all' : 'idx-grid-two'}` }, shown.map((x) => h('button', {
    class: 'idx-cell', onClick: () => indexSheet(x),
  },
    h('span', { class: 'idx-name' }, x.name || x.code),
    h('span', { class: 'idx-val' },
      h('span', { class: 'num' }, x.close != null ? num(x.close) : '—'),
      pctEl(x.pct))))));
  return wrap;
}

/* 股票列表 */
VIEWS.stocks = () => {
  const f = State.filters.stocks;
  const all = [...DB.stocks.values()];
  const mkts = ['all', 'SH', 'SZ', 'BJ', 'HK', 'US'];
  const wrap = h('div', { class: 'pane-inner' });
  const results = h('div');
  const noteCount = (code) => notesOfCode(code).length + eventsOfCode(code).length + reportsOfCode(code).length;
  /* 5585 只股票一次性建行会出 6.7 万个节点、首屏 500ms+，真机明显卡顿。
     改成首屏 200 行 + 滚到底自动追加下一批（不重置滚动位置，总数文案不变）。 */
  const PAGE = 200;
  let list = [];
  let shown = 0;
  let card = null;
  let scrollEl = null;

  const stockRow = (s) => {
    const links = linksOfCode(s.code);
    const total = conceptCountOfCode(s.code);
    const core = links.filter((l) => l.strength === '核心').length;
    return row({
      title: hl(s.name, f.kw),
      sub: `<span class="code">${hl(s.code, f.kw)}</span>${s.industry ? ' · ' + esc(s.industry) : ''}`,
      right: h('span', { class: 'row-meta' },
        h('span', { class: `dot ${s.status || 'watch'}` }),
        h('span', { class: 't3' }, total ? (core ? `${total} 概念 / ${core} 核心` : `${total} 概念`) : '无概念'),
        s.price ? h('span', { class: 't2 num' }, num(s.price)) : null),
      onClick: () => push({ type: 'stock', code: s.code }),
    });
  };
  const moreRows = () => {
    if (!card || shown >= list.length) return;
    const frag = document.createDocumentFragment();
    list.slice(shown, shown + PAGE).forEach((s) => frag.append(stockRow(s)));
    card.append(frag);
    shown += Math.min(PAGE, list.length - shown);
  };
  const onScroll = () => {
    if (!scrollEl || shown >= list.length) return;
    if (scrollEl.scrollTop + scrollEl.clientHeight > scrollEl.scrollHeight - 400) moreRows();
  };
  const paint = () => {
    const kw = f.kw.toLowerCase();
    list = all.filter((s) => (f.mkt === 'all' || s.market === f.mkt) && (!kw || matchStock(s, kw)));
    if (f.sort === 'name') list.sort((a, b) => a.name.localeCompare(b.name, 'zh'));
    else if (f.sort === 'notes') list.sort((a, b) => noteCount(b.code) - noteCount(a.code));
    else if (f.sort === 'status') list.sort((a, b) => String(a.status).localeCompare(String(b.status)));
    else list.sort((a, b) => a.code.localeCompare(b.code));
    results.innerHTML = '';
    shown = 0;
    card = null;
    if (!list.length) {
      results.append(emptyState(kw ? '没有匹配的股票' : '还没有股票', '',
        { label: '新增股票', onClick: () => editStock() }));
      return;
    }
    card = h('div', { class: 'card' });
    results.append(card);
    moreRows();
    /* 首屏没填满（大屏 / 筛选后条数少）时继续补，保证一屏内可滚 */
    if (scrollEl) {
      requestAnimationFrame(() => {
        while (scrollEl && scrollEl.scrollHeight <= scrollEl.clientHeight + 40 && shown < list.length) moreRows();
      });
    }
  };
  const sb = searchField('代码 / 名称 / 拼音首字母', (v) => { f.kw = v; paint(); }, f.kw, 'stocksInput');
  const scroll = h('div', { class: 'scroll' }, h('div', { class: 'content' },
    sb.el,
    indexStrip(),
    h('div', { class: 'segbar' }, seg(mkts.map((m) => ({ value: m, label: m === 'all' ? '全部' : m }), ), f.mkt, (v) => { f.mkt = v; render(); })),
    h('div', { class: 'segbar' }, seg([
      { value: 'code', label: '按代码' }, { value: 'name', label: '按名称' },
      { value: 'notes', label: '按资料数' }, { value: 'status', label: '按状态' },
    ], f.sort, (v) => { f.sort = v; paint(); })),
    results));
  wrap.append(navbar({
    title: '股票', large: '股票',
    subtitle: `${all.length} 只股票 · ${linkTotal() || '—'} 条概念关联`,
    right: { icon: 'plus', label: '新增', onClick: () => editStock() },
  }), scroll);
  scrollEl = scroll;
  scroll.addEventListener('scroll', onScroll, { passive: true });
  paint();
  wireNav(scroll);
  return wrap;
};

/* 资料时间线（资料 + 事件 + 研报） */
VIEWS.timeline = () => {
  const f = State.filters.timeline;
  const items = timelineOf({ kinds: f.kind === 'all' ? undefined : [f.kind] });
  const wrap = h('div', { class: 'pane-inner' });
  const results = h('div');
  const credOf = (x) => {
    const s = getSource(x.source_id);
    return s ? s.credibility || 'B' : 'B';
  };
  const paint = () => {
    const kw = f.kw.toLowerCase();
    let list = items.filter((x) => {
      if (f.cred !== 'all' && credOf(x) !== f.cred) return false;
      if (x.kind === 'report') {
        if (f.type !== 'all' && normReportType(x.report_type) !== f.type) return false;
        if (f.rating !== 'all' && String(x.rating || '') !== f.rating) return false;
        if (f.fy !== 'all' && forecastYears(x.id).indexOf(f.fy) < 0) return false;
        if (f.tpMin != null && !(x.target_price != null && Number(x.target_price) >= f.tpMin)) return false;
        if (f.tpMax != null && !(x.target_price != null && Number(x.target_price) <= f.tpMax)) return false;
        if (f.org && f.org !== 'all' && String(x.org || '') !== f.org) return false;
        if (f.days && f.days !== 'all' && x.date) {
          const cut = new Date(Date.now() - Number(f.days) * 86400000).toISOString().slice(0, 10);
          if (String(x.date).slice(0, 10) < cut) return false;
        }
      } else if (f.type !== 'all' || f.rating !== 'all' || f.fy !== 'all'
        || (f.org && f.org !== 'all') || (f.days && f.days !== 'all')
        || f.tpMin != null || f.tpMax != null) {
        /* 研报维度只作用于研报；其它类型不因研报筛选被误杀，除非当前只看研报 */
        if (f.kind === 'report') return false;
      }
      if (!kw) return true;
      return searchText(x.title, x.summary, x.content, x.desc, x.org, x.source_name, x.tags,
        x.kind === 'report' ? primaryNamesOfReport(x.id, 50).text : '',
        Array.isArray(x.analysts) ? x.analysts.join(' ') : x.analysts,
        REPORT_TYPE_LABEL[x.report_type] || x.report_type,
        Array.isArray(x.key_points) ? x.key_points.join(' ') : '',
        Array.isArray(x.risks) ? x.risks.join(' ') : '').includes(kw);
    });
    results.innerHTML = '';
    if (!list.length) {
      results.append(emptyState('没有资料', '',
        { label: '新增资料', onClick: () => editNote() }));
      return;
    }
    /* 首屏只铺 60 行，其余点「继续加载」再追加（v9.5）：
       806 篇研报一次性铺开会建 9.3k 个节点、桌面 Chromium 也要 150ms+，真机更明显。
       按日期分组保留，只是给总行数设预算，滚动位置与分组标题都不变。 */
    const STEP = 60;
    const sig = [f.kind, f.kw, f.cred, f.type, f.rating, f.fy, f.org, f.days, f.tpMin, f.tpMax].join('|');
    if (f._sig !== sig) { f._sig = sig; f.limit = STEP; }
    const budget0 = f.limit || STEP;
    let budget = budget0;
    let rest = 0;
    const byDate = new Map();
    list.forEach((x) => { const k = x.date || '未标日期'; if (!byDate.has(k)) byDate.set(k, []); byDate.get(k).push(x); });
    [...byDate.entries()].forEach(([date, arr]) => {
      if (budget <= 0) { rest += arr.length; return; }
      const take = arr.slice(0, budget);
      rest += arr.length - take.length;
      budget -= take.length;
      results.append(group(fullDate(date), take.map((x) => timelineRow(x, f.kw))));
    });
    if (rest > 0) {
      results.append(h('div', { class: 'btn-row' }, h('button', {
        class: 'btn small', onClick: () => { f.limit = (f.limit || STEP) + STEP * 2; paint(); },
      }, `继续加载（还有 ${rest} 条）`)));
    }
  };
  const sb = searchField('搜索标题、正文、来源', (v) => { f.kw = v; paint(); }, f.kw, 'timelineInput');
  const scroll = h('div', { class: 'scroll' }, h('div', { class: 'content' },
    sb.el,
    h('div', { class: 'segbar' }, seg([
      { value: 'all', label: '全部' }, { value: 'note', label: '资料' },
      { value: 'event', label: '事件' }, { value: 'report', label: '研报' },
    ], f.kind, (v) => { f.kind = v; render(); })),
    h('div', { class: 'chips' }, [
      { value: 'all', label: '全部可信度' }, { value: 'A', label: 'A 权威' },
      { value: 'B', label: 'B 一般' }, { value: 'C', label: 'C 待考' },
    ].map((o) => h('button', { class: `chip ${f.cred === o.value ? 'on' : ''}`, onClick: () => { f.cred = o.value; render(); } }, o.label))),
    reportFilterStrip(f, items),
    filterPanel(f),
    results));
  wrap.append(navbar({
    title: '资料', large: '资料',
    subtitle: `${items.length} 条`,
    right: { icon: 'plus', label: '新增', onClick: () => addMaterial() },
  }), scroll);
  paint();
  wireNav(scroll);
  return wrap;
};

/* 研报快筛条（v9.5）：券商 + 时间范围。只在「研报」视图出现，两行 chips，不占展开面板。
   券商按当前列表里的实际篇数排序，只给前 8 家，避免 60+ 家铺满屏。 */
function reportFilterStrip(f, items) {
  const reports = (items || []).filter((x) => x.kind === 'report');
  if (f.kind !== 'report' || !reports.length) return h('div', { style: { display: 'none' } });
  const cnt = new Map();
  reports.forEach((r) => { const o = r.org || '（未知机构）'; cnt.set(o, (cnt.get(o) || 0) + 1); });
  const tops = [...cnt.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  const orgs = [{ value: 'all', label: '全部券商', count: reports.length }]
    .concat(tops.map(([o, n]) => ({ value: o, label: o.replace(/股份有限公司|证券股份|有限公司/g, ''), count: n })));
  const days = [{ value: 'all', label: '全部时间' }, { value: '7', label: '近 7 天' }, { value: '30', label: '近 30 天' }];
  const el = h('div');
  el.append(chips(orgs, f.org || 'all', (v) => { f.org = v; render(); }));
  el.append(chips(days, f.days || 'all', (v) => { f.days = v; render(); }));
  return el;
}

/* 资料页筛选面板（v6.3）：研报维度默认折起，只有点开才展开，避免首屏被筛选项占满。
   分析师/报告类型/评级/目标价区间/预测年度都作用在研报上；其它类型不受影响。 */
function filterPanel(f) {
  const active = (f.type !== 'all') || (f.rating !== 'all') || (f.fy !== 'all')
    || f.tpMin != null || f.tpMax != null;
  const head = h('button', { class: 'more', onClick: () => { f.open = !f.open; render(); } },
    `筛选${active ? ' · 已设条件' : ''} ${f.open ? '收起' : '展开'}`);
  const box = h('div', { class: 'chips', style: { display: f.open ? '' : 'none', flexWrap: 'wrap', gap: '8px' } });
  if (f.open) {
    const types = [{ value: 'all', label: '全部类型' }].concat(
      REPORT_TYPE_ORDER.map((t) => ({ value: t, label: REPORT_TYPE_LABEL[t] })));
    box.append(chips(types, f.type, (v) => { f.type = v; render(); }));
    const ratings = [{ value: 'all', label: '全部评级' }].concat(
      ['买入', '增持', '中性', '减持', '持有', '推荐'].map((r) => ({ value: r, label: r })));
    box.append(chips(ratings, f.rating, (v) => { f.rating = v; render(); }));
    const fys = ['all'].concat([...new Set((DB.reportForecasts || []).map((x) => x.fiscal_year).filter(Boolean))]
      .sort((a, b) => fyNum(a) - fyNum(b)));
    box.append(chips(fys.map((y) => ({ value: y, label: y === 'all' ? '全部年度' : y })), f.fy,
      (v) => { f.fy = v; render(); }));
    const numInput = (ph, val, onSet) => {
      const i = h('input', { type: 'number', inputmode: 'decimal', placeholder: ph, value: val == null ? '' : String(val),
        style: { width: '96px' } });
      i.addEventListener('change', () => { const v = i.value.trim(); onSet(v === '' ? null : Number(v)); render(); });
      return i;
    };
    box.append(h('div', { class: 'chips', style: { alignItems: 'center' } },
      h('span', { class: 't3' }, '目标价'),
      numInput('最低', f.tpMin, (v) => { f.tpMin = v; }),
      h('span', { class: 't3' }, '–'),
      numInput('最高', f.tpMax, (v) => { f.tpMax = v; }),
      h('button', { class: 'chip', onClick: () => {
        f.type = 'all'; f.rating = 'all'; f.fy = 'all'; f.tpMin = null; f.tpMax = null; render();
      } }, '重置')));
  }
  return h('div', { class: 'filterbar', style: { padding: '0 4px 6px' } }, head, box);
}

/* 最近搜索（v7.1）：最多 9 条、去重、按时间倒序；清空要二次确认，清完写回存储并立刻回空态 */
const RECENT_MAX = 9;
function pushRecent(kw) {
  const v = String(kw || '').trim();
  if (!v) return;
  const rest = State.recent.filter((x) => x !== v);
  State.recent = [v, ...rest].slice(0, RECENT_MAX);
  Store.set('recent', State.recent);
}
async function clearRecent() {
  const okGo = await askConfirm('清空搜索记录', '确认清空全部搜索记录？', '清空');
  if (!okGo) return;
  State.recent = [];                 /* 内存先清，避免界面还读得到旧数组 */
  State.recent.length = 0;
  try { await Store.set('recent', []); } catch (e) { /* 落盘失败不阻断界面清空 */ }
  toast('搜索记录已清空');
  render();
}
/* 通用二次确认：返回 Promise<boolean>；取消/关闭都算 false */
function askConfirm(title, text, okLabel = '确认', danger = true) {
  return new Promise((resolve) => {
    let answered = false;
    const answer = (v) => { if (!answered) { answered = true; resolve(v); } };
    const sh = sheet({
      title,
      body: h('div', { class: 'form-group' }, h('p', { class: 'hint', style: { padding: '4px 4px', lineHeight: '1.7' } }, text)),
      submitLabel: okLabel,
      onSubmit: () => { answer(true); return true; },
      onCancel: () => answer(false),
    });
    /* sheet 的 danger 参数是「危险回调」而不是样式开关，这里只把提交按钮染成红色 */
    const okBtn = sh.el.querySelector('.sheet-nav button.strong');
    if (okBtn && danger) okBtn.classList.add('danger');
  });
}

function kindBadge(kind) {
  const map = { note: ['资料', 'accent'], event: ['事件', 'core'], report: ['研报', 'rel'] };
  const [label, cls] = map[kind] || ['资料', 'edge'];
  return h('span', { class: `badge ${cls}` }, label);
}
function timelineRow(x, kw) {
  const title = x.title || '（无标题）';
  const chipsEl = x.kind === 'report' ? reportChips(x) : null;
  const meta = [];
  if (x.kind === 'note') meta.push(x.type || '资料');
  if (x.kind === 'event') meta.push(x.kind2 || x.kind_label || '', x.impact ? `影响：${x.impact}` : '');
  if (x.kind === 'report') {
    const cov = primaryNamesOfReport(x.id);
    meta.push(x.org || '', REPORT_TYPE_LABEL[x.report_type] || x.report_type || '',
      Array.isArray(x.analysts) && x.analysts.length ? x.analysts.join('/') : '',
      x.rating ? `评级：${x.rating}` : '',
      x.target_price != null ? `目标价 ${num(x.target_price)}` : '',
      cov.total ? `主覆盖 ${cov.text}${cov.more ? ` 等 ${cov.total} 只` : ''}` : '',
      (x.status || 'active') === 'withdrawn' ? '已撤回' : '');
  }
  const src = getSource(x.source_id);
  const sub = [meta.filter(Boolean).join(' · '), src ? src.publisher || src.title : x.source_name].filter(Boolean).join(' · ');
  return row({
    top: chipsEl,
    title: hl(title, kw),
    sub: hl(sub, kw),
    right: h('span', { class: 'row-meta' }, pendingBadge(x), x.importance ? importance(x.importance) : null),
    onClick: () => push({ type: x.kind, id: x.id }),
  });
}

/* 全局搜索 */
VIEWS.search = () => {
  const f = State.filters.search;
  const wrap = h('div', { class: 'pane-inner' });
  const results = h('div');
  const scopes = [
    { value: 'all', label: '全部' }, { value: 'concepts', label: '概念' },
    { value: 'stocks', label: '股票' }, { value: 'material', label: '资料' },
  ];
  const paint = () => {
    const kw = f.kw.toLowerCase();
    results.innerHTML = '';
    if (!kw) {
      const rec = State.recent;
      if (rec.length) {
        results.append(group(`最近搜索 · ${rec.length}`, rec.map((r) => row({
          title: esc(r), lead: 'clock',
          onClick: () => { f.kw = r; render(); },
        })), { label: '清空', onClick: clearRecent }));
      } else {
        results.append(emptyState('暂无最近搜索', ''));
      }
      return;
    }
    const out = [];
    if (f.scope === 'all' || f.scope === 'concepts') {
      const cs = [...DB.concepts.values()].filter((c) => matchConcept(c, kw)).slice(0, 12);
      if (cs.length) out.push(group(`概念 · ${cs.length}`, cs.map((c) => row({
        title: hl(c.name, f.kw),
        sub: `${c.category || '概念'} · ${Math.max(linksOfCid(c.id).length, (IX.thsByCid.get(c.id) || {}).n || 0)} 只股票`,
        onClick: () => push({ type: 'concept', id: c.id }),
      }))));
    }
    if (f.scope === 'all' || f.scope === 'stocks') {
      const ss = [...DB.stocks.values()].filter((s) => matchStock(s, kw)).slice(0, 15);
      if (ss.length) out.push(group(`股票 · ${ss.length}`, ss.map((s) => row({
        title: hl(s.name, f.kw),
        sub: `<span class="code">${hl(s.code, f.kw)}</span>${s.industry ? ' · ' + esc(s.industry) : ''}`,
        onClick: () => push({ type: 'stock', code: s.code }),
      }))));
    }
    if (f.scope === 'all' || f.scope === 'material') {
      const mats = timelineOf().filter((x) => searchText(x.title, x.summary, x.content, x.desc, x.org, x.source_name,
        Array.isArray(x.analysts) ? x.analysts.join(' ') : '',
        REPORT_TYPE_LABEL[x.report_type] || x.report_type,
        Array.isArray(x.key_points) ? x.key_points.join(' ') : '').includes(kw)).slice(0, 20);
      if (mats.length) out.push(group(`资料 · ${mats.length}`, mats.map((x) => timelineRow(x, f.kw))));
      const biz = DB.business.filter((b) => searchText(b.name, b.detail, b.kind).includes(kw)).slice(0, 8);
      if (biz.length) out.push(group(`业务 · ${biz.length}`, biz.map((b) => row({
        title: hl(b.name, f.kw),
        sub: `${esc(stockName(b.code))} · ${b.kind || '主营'}`,
        onClick: () => push({ type: 'stock', code: b.code }),
      }))));
    }
    if (!out.length) {
      results.append(emptyState('没有找到结果', `「${f.kw}」暂无记录`,
        { label: '新增概念', onClick: () => editConcept({ name: f.kw }) }));
      return;
    }
    out.forEach((o) => results.append(o));
  };
  const sb = searchField('搜索概念、股票、资料、业务', (v) => {
    f.kw = v;
    if (v) pushRecent(v);
    paint();
  }, f.kw);
  sb.input.id = 'searchInput';
  const scroll = h('div', { class: 'scroll' }, h('div', { class: 'content' },
    sb.el,
    h('div', { class: 'segbar' }, seg(scopes, f.scope, (v) => { f.scope = v; paint(); })),
    results));
  wrap.append(navbar({ title: '搜索', large: '搜索' }), scroll);
  paint();
  wireNav(scroll);
  return wrap;
};

/* 本地占用（v9.2）：navigator.storage.estimate() 给总量，逐键累加拆出主库 / 分片 / 其他。
   量不出的项一律显示「—」，不猜。结果缓存在 State.storage，只有点「重新计算」才重扫。 */
function bytesOf(v) {
  if (v == null) return 0;
  if (v instanceof Uint8Array) return v.byteLength;
  if (typeof ArrayBuffer === 'function' && v instanceof ArrayBuffer) return v.byteLength;
  if (typeof v === 'string') return v.length * 2;
  try { return JSON.stringify(v).length * 2; } catch (e) { return 0; }
}
const MB = (b) => (b == null ? '—' : (b / 1048576).toFixed(2));
async function measureStorage() {
  const out = { at: Date.now(), quota: null, usage: null, kernel: null, docs: null, shards: null, other: null };
  try {
    if (navigator.storage && navigator.storage.estimate) {
      const est = await navigator.storage.estimate();
      out.usage = est && est.usage != null ? est.usage : null;
      out.quota = est && est.quota != null ? est.quota : null;
    }
  } catch (e) { /* 拿不到就一律 — */ }
  try {
    const rid0 = activeRid();
    out.kernel = bytesOf(await Store.get(rid0 ? kernelKeyFor(rid0) : V7.K));
    out.docs = bytesOf(await Store.get(rid0 ? docsKeyFor(rid0) : V7.D));
    let shard = 0;
    const keys = rid0 ? await Store.keys('shard8:' + String(rid0) + ':') : [];
    for (const k of keys) shard += bytesOf(await Store.get(k));
    out.shards = shard;
    if (out.usage != null) out.other = Math.max(0, out.usage - shard - out.kernel - out.docs);
  } catch (e) { /* 部分键读不到：保持 null */ }
  State.storage = out;
  return out;
}
function storageLine(st) {
  if (!st) return '尚未统计';
  const main = (st.kernel != null || st.docs != null) ? (st.kernel || 0) + (st.docs || 0) : null;
  if (st.usage == null && main == null && st.shards == null) return '本机不支持统计，显示 —';
  return `${MB(st.usage)} MB（主库 ${MB(main)} · 分片 ${MB(st.shards)} · 其他 ${MB(st.other)}）`;
}

/* 设置（v9.2：只保留 深色模式 / 数据同步 / 时效提醒 / 关于 四处入口，
   本地文件导入并入「数据同步」弹层的次要动作，不再与同步并列成两条路径） */
/* 关于页的「库内概览」：默认折叠成一行标题，展开才有计数与本地占用（状态记在 settings.aboutCollapsed） */
function aboutBlock(c) {
  const st = State.settings;
  const open = !st.aboutCollapsed;
  const head = h('div', {
    class: 'row', role: 'button', tabindex: '0',
    onClick: () => { st.aboutCollapsed = !st.aboutCollapsed; Store.set('settings', st); render(); },
  }, h('span', { class: 'grow' },
    h('span', { class: 't1' }, '库内概览'),
    h('span', { class: 't2' }, open ? '点击收起' : '点击展开：计数与本地占用')),
  h('span', { class: 'chev', html: open ? I.chevDown || I.chev : I.chev }));
  if (!open) return h('div', null, head);
  const sd = State.storage;
  return h('div', null, head,
    h('div', { class: 'kv-grid', style: { margin: '0 0 0', padding: '4px 12px 12px' } },
      kv('股票', DB.stocks.size || c.stocks), kv('概念', DB.concepts.size || c.concepts),
      kv('关联', linkTotal()), kv('资料', DB.notes.size + DB.events.size + DB.reports.size),
      kv('摘录', excCount()), kv('研报', DB.reports.size || c.reports || 0),
      kv('行情', c.quotes), kv('快照日', (DB.market && DB.market.meta && DB.market.meta.quote_date) || '—'),
      kv('来源', DB.sources.size || c.sources), kv('冲突', DB.conflicts.length)),
    h('div', { class: 'row' }, h('span', { class: 'grow' },
      h('span', { class: 't1' }, '数据库占用'),
      h('span', { class: 't2' }, storageLine(sd))),
      h('button', { class: 'btn small', onClick: async () => {
        await measureStorage(); render();
      } }, sd ? '重新计算' : '统计')));
}

const nfmt = (v) => (v == null ? '—' : Number(v).toLocaleString('en-US'));
VIEWS.settings = () => {
  const wrap = h('div', { class: 'pane-inner' });
  const st = State.settings;
  const c = DB.meta.counts || {};
  const lastMaster = st.lastMasterSyncAt || st.lastSync || '';
  if (!State.storage && !State.storageRunning) {
    State.storageRunning = true;
    setTimeout(() => {
      measureStorage().then(() => { State.storageRunning = false; renderSafe(); })
        .catch(() => { State.storageRunning = false; });
    }, 30);
  }
  const ver = (DB.meta && DB.meta.hash) ? String(DB.meta.hash).slice(0, 8) : '—';
  const snap = (DB.market && DB.market.meta && DB.market.meta.quote_date) ? DB.market.meta.quote_date : '';
  const syncSub = Sync.running
    ? `同步中：${Sync.phase}`
    : [
      `版本 ${ver}`,
      lastMaster ? dateTime(lastMaster) : '尚未同步',
      `概念 ${nfmt(DB.concepts.size || c.concepts)} · 关联 ${nfmt(c.links_ths != null ? c.links_ths + (c.links_own || 0) : linkTotal())}`,
      `研报 ${nfmt(DB.reports.size || c.reports)} · 行情 ${snap || '—'}`,
    ].join(' · ');
  const syncRow = h('div', { class: 'row', role: 'button', tabindex: '0', onClick: openSync },
    h('span', { class: 'grow' },
      h('span', { class: 't1' }, '数据同步'),
      h('span', { class: 't2' }, syncSub)),
    h('button', { class: 'btn small primary', disabled: Sync.running,
      onClick: (e) => {
        e.stopPropagation();
        const u = (State.settings.syncUrl || DEFAULT_SYNC).trim();
        startSync(u || DEFAULT_SYNC);
      } },
      Sync.running ? `${Math.round(Sync.progress * 100)}%` : '立即同步'));
  const scroll = h('div', { class: 'scroll' }, h('div', { class: 'content' },
    group('外观', [
      h('div', { class: 'row' }, h('span', { class: 'grow' },
        h('span', { class: 't1' }, '深色模式'),
        h('span', { class: 't2' }, '跟随系统，或强制浅色 / 深色'))),
      h('div', { class: 'row segrow' },
        seg([{ value: 'auto', label: '跟随系统' }, { value: 'light', label: '浅色' }, { value: 'dark', label: '深色' }],
          st.theme, (v) => { st.theme = v; applyTheme(); Store.set('settings', st); render(); })),
    ]),
    group('数据', [
      syncRow,
      row({ title: '时效提醒', sub: `${liveAlerts().length} 条在有效期内 · 解禁 / 风险监控 / 严重异动`, lead: 'flag',
        onClick: () => push({ type: 'alerts' }) }),
      h('div', { class: 'hint', style: { padding: '0 16px 12px' } },
        `时效资料（避雷针）发布 ${ttlDays()} 天后自动移除，原文不在本地留存。`),
    ]),
    group('关于', [
      h('div', { class: 'row' }, h('span', { class: 'grow' }, h('span', { class: 't1' }, '发财数据助手')), h('span', { class: 'val' }, `v${appVersion()} · 数据结构 v${DB.meta.schema || 7}`)),
      h('div', { class: 'row' }, h('span', { class: 'grow' }, h('span', { class: 't1' }, '数据版本')), h('span', { class: 'val mono' }, DB.meta.hash || '—')),
      h('div', { class: 'row' }, h('span', { class: 'grow' }, h('span', { class: 't1' }, '生成时间')), h('span', { class: 'val' }, dateTime(DB.meta.generated_at))),
      aboutBlock(c),
      row({ title: '更新记录', sub: `${DB.changelog.length} 条变更 · 新增 / 修改 / 失效 / 修正`, lead: 'clock', onClick: () => push({ type: 'changes' }) }),
      row({ title: '待核实与冲突', sub: `${DB.conflicts.length} 条冲突 · ${countPending()} 条待核实`, lead: 'flag', onClick: () => push({ type: 'review' }) }),
      row({ title: '入库批次', sub: `${DB.batches.length} 批 · 最近 ${DB.batches[0] ? shortDate(DB.batches[0].date) : '—'}`, lead: 'doc', onClick: () => push({ type: 'batches' }) }),
      row({ title: '导出备份与本地编辑', sub: Changes.count() ? `${Changes.count()} 条待回传 · 备份为单文件` : '备份当前全部数据 / 回传本地编辑', lead: 'upload',
        onClick: () => sheet({ title: '导出', body: h('div', { class: 'form-group' },
          h('div', { class: 'btn-row' },
            h('button', { class: 'btn', onClick: () => { closeAllSheets(); exportBackup(); } }, '导出备份'),
            h('button', { class: 'btn', onClick: () => { closeAllSheets(); exportChanges(); } }, '导出本地编辑'))) }) }),
    ]),
    group('免责声明', [
      h('div', { class: 'legal' },
        h('p', null, '本应用数据来自公开渠道的披露与整理，仅供参考，不构成任何投资建议。'),
        h('p', null, '数据可能存在遗漏、延迟或整理误差，涉及决策请以交易所、上市公司公告等原始来源为准。'),
        h('p', null, '行情与龙虎榜仅保留最新一个交易日的快照；时效资料在有效期后自动移除。'),
        h('p', null, '如相关内容侵犯权益，可联系作者邮箱 ',
          h('a', { href: 'mailto:475441788@qq.com', class: 'link' }, '475441788@qq.com'), ' 删除。')),
    ]),
  ));
  wrap.append(navbar({ title: '设置', large: '设置' }), scroll);
  wireNav(scroll);
  return wrap;
};

/* 折叠分组（v9.7）：默认收起，是否展开记在 settings.recFold[key]（true=展开）。
   只切 DOM、不整页 render，展开时滚动位置不会跳回顶部；正文首次展开才构建。 */
function recFold(key, title, summary, makeBody) {
  const st = State.settings;
  if (!st.recFold || typeof st.recFold !== 'object') st.recFold = {};
  const body = h('div', { class: 'fold-body', style: { display: 'none' } });
  let built = false;
  const sync = () => {
    const open = st.recFold[key] === true;
    fold.classList.toggle('open', open);
    head.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open && !built) { body.append(makeBody()); built = true; }
    body.style.display = open ? '' : 'none';
  };
  const head = h('button', {
    class: 'fold-head', type: 'button', 'aria-expanded': 'false',
    onClick: () => {
      st.recFold[key] = !(st.recFold[key] === true);
      Store.set('settings', st);
      sync();
    },
  }, h('span', { class: 'ft' }, title),
    h('span', { class: 'fs' }, summary || ''),
    h('span', { class: 'fchev', html: I.chev }));
  const fold = h('div', { class: 'fold' }, head, body);
  sync();
  return fold;
}

/* 「为什么今天没有推荐」：把条目的 wait_condition / risk_reason 归并成 Top 卡点。
   这些原因后端本来就算好了，但只写在条目详情里，用户看不到全貌。 */
function recBlockReasons(list) {
  const cnt = new Map();
  list.forEach((it) => {
    if (it.status === 'recommended') return;
    const raw = it.status === 'risk' ? (it.risk_reason || '') : (it.wait_condition || '');
    if (!raw) return;
    raw.split('；').forEach((one) => {
      let k = one.replace(/（[^）]*）/g, '').trim();
      if (!k) return;
      if (k.length > 22) k = k.slice(0, 21) + '…';
      cnt.set(k, (cnt.get(k) || 0) + 1);
    });
  });
  return [...cnt.entries()].sort((a, b) => b[1] - a[1]).slice(0, 4);
}

/* 顶部结论卡（v9.7）：原先这里是一段免责声明 + 平铺的批次信息 + 三块空态，
   首屏全被这些占满；现在只留「几条推荐 / 各名单多少条 / 主要卡在哪」。 */
function recSummaryCard(rec, meta) {
  const list = Array.isArray(rec.items) ? rec.items : [];
  const nRec = list.filter((x) => x.status === 'recommended').length;
  const nWatch = list.filter((x) => x.status === 'watch').length;
  const nRisk = list.filter((x) => x.status === 'risk').length;
  const rows = [
    h('div', null,
      h('span', { class: 'rs-num' }, String(nRec)),
      h('span', { class: 'rs-unit' }, '条通过推荐门槛')),
    h('div', { class: 'rs-meta' },
      `${list.length} 条参评 · 观察 ${nWatch} · 风险 ${nRisk}`),
  ];
  const why = recBlockReasons(list);
  if (!nRec && why.length) {
    rows.push(h('div', { class: 'rs-why' },
      h('b', null, '主要卡点：'),
      why.map(([k, v], i) => `${i ? ' · ' : ''}${k} ${v} 条`).join('')));
  }
  /* 板块推荐位为空时如实说明原因（v3 口径）：只认行业级直接证据，不放宽门槛 */
  const sg = meta && meta.sector_gate;
  if (sg && !(sg.recommended > 0) && sg.reason) {
    rows.push(h('div', { class: 'rs-why' },
      h('b', null, '板块推荐位 0 条：'),
      `门槛只认行业级直接证据（政策命中 ${sg.policy_hit ?? 0} 条）· `
      + `${sg.only_constituent ?? 0} 个板块仅有成分股归属证据 · ${sg.no_evidence ?? 0} 个无支持证据；`
      + '不用成分股证据或合成指数凑数'));
  }
  return h('div', { class: 'rec-sum' }, rows);
}

/* 板块推荐位为空的口径说明（v3）：缺行业级直接证据，如实写明，不凑数 */
function recSectorGateGroup(sg) {
  const g = h('div', { class: 'group' });
  g.append(h('div', { class: 'group-head' },
    h('span', null, '板块推荐位（0 条）'),
    h('span', { class: 'group-sub' }, '口径说明')));
  const card = h('div', { class: 'card' });
  card.append(h('div', { class: 'row' },
    h('div', { class: 'row-main' },
      h('div', { class: 'row-title' }, '为什么今天没有推荐板块'),
      h('div', { class: 'row-sub' }, sg.reason))));
  card.append(h('div', { class: 'row' },
    h('div', { class: 'row-main' },
      h('div', { class: 'row-sub' },
        `门槛：${sg.gate || 'multi_source_gate.sector_direct_evidence.kinds=[policy]'} · `
        + `行业级证据命中 ${sg.policy_hit ?? 0} 条 · 仅有成分股证据 ${sg.only_constituent ?? 0} 个 · `
        + `无支持证据 ${sg.no_evidence ?? 0} 个`))));
  g.append(card);
  return g;
}

/* 板块趋势观察区（第四批 P2-8）：与正式推荐严格分开，措辞不混用 */
function recSectorWatchGroup(w) {
  if (!w || !Array.isArray(w.items) || !w.items.length) return null;
  const g = h('div', { class: 'group' });
  g.append(h('div', { class: 'group-head' },
    h('span', null, '板块趋势观察（观察项，不构成正式推荐）'),
    h('span', { class: 'group-sub' }, `行业指数 ${w.total || w.items.length} 个 · ${w.as_of || ''}`)));
  const card = h('div', { class: 'card' });
  w.items.slice(0, 8).forEach((it) => {
    const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(2)}%`);
    const br = (v) => (v == null ? '—' : `${Math.round(v * 100)}%`);
    card.append(h('div', { class: 'row' },
      h('div', { class: 'row-main' },
        h('div', { class: 'row-title' }, it.name),
        h('div', { class: 'row-sub' },
          `近 5 日 ${pct(it.ret5)} · 近 20 日 ${pct(it.ret20)} · 成分股 5 日上涨占比 ${br(it.breadth5)}`
          + ` · 成分股 ${it.constituents ?? '—'} 只`))));
  });
  card.append(h('div', { class: 'row' },
    h('div', { class: 'row-main' },
      h('div', { class: 'row-sub' }, w.policy || '观察项，不构成正式推荐'))));
  g.append(card);
  return g;
}

/* 机会推荐列表（v9.7）：顶部只留结论卡；市场环境原位默认折叠；批次信息挪到页面最底部默认折叠。
   v9.13：只显示最新批次，批次切换卡片已移除 */
VIEWS.rec = () => {
  const wrap = h('div', { class: 'pane-inner' });
  const rec = DB.rec;
  const meta = rec && rec.meta ? rec.meta : {};
  const runs = Array.isArray(meta.runs) ? meta.runs : [];
  const latestId = meta.latest_run_id != null ? meta.latest_run_id : (runs[0] && runs[0].id);

  /* 只认最新批次：同步包若同时带了历史批次条目（旧导出逻辑），这里滤掉，避免同一天
     v1+v2 条目叠成两倍（2026-12-11 出现「26 条参评 → 52 条」就是这个原因） */
  const allRecItems = rec ? (rec.items || []).filter((x) => x) : [];
  /* 带 run_id 的条目按最新批次过滤；不带 run_id 的老包条目一律保留（否则老包会被滤成空页） */
  const liveItems = allRecItems.filter(
    (x) => x.run_id == null || String(x.run_id) === String(latestId));
  const live = rec ? { ...rec, items: liveItems.length ? liveItems : allRecItems } : rec;

  const content = h('div', { class: 'content' });
  const scroll = h('div', { class: 'scroll' }, content);

  /* 银行股息分析入口（v9.12）：窄卡片放机会页最上方，不随推荐批次切换变化 */
  content.append(bankDivEntryCard());
  if (!rec) {
    content.append(emptyState('本次同步包未包含机会推荐数据', '同步最新数据包后可查看每日机会推荐'));
  } else if (meta.empty === true && !(Array.isArray(rec.items) && rec.items.length)) {
    content.append(emptyState('今日暂无符合标准的推荐', meta.empty_reason || ''));
  } else {
    /* v9.13：机会页只显示最新批次——原来的「2026-12-15 v1 / 12-14 v1 / 12-11 v8」批次切换卡片
       整块去掉，历史批次不再能在这里切换（老批次明细本来也不随同步包下发，切过去只有空态）。 */
    content.append(recSummaryCard(live, meta));
    /* 市场环境：位置不动，明细默认折叠，摘要行常驻 */
    content.append(recMarketSection(live));
    content.append(recTrendsSection(live));
    /* 推荐三节：一条都没有时不再连排三块空态（结论卡已说明），有则只渲染非空的节 */
    const recBuckets = [['concept', '推荐概念'], ['sector', '推荐行业板块'], ['stock', '推荐股票']];
    const hasRec = recBuckets.some(([b]) => (live.items || []).some((x) => x.status === 'recommended' && x.kind === b));
    if (hasRec) {
      recBuckets.forEach(([b, t]) => {
        if ((live.items || []).some((x) => x.status === 'recommended' && x.kind === b)) {
          content.append(recItemsSection(live, b, t));
        }
      });
    }
    if (meta.sector_gate && !(meta.sector_gate.recommended > 0)) {
      content.append(recSectorGateGroup(meta.sector_gate));
    }
    const _watch = recSectorWatchGroup(meta.sector_watch);
    if (_watch) content.append(_watch);
    content.append(recItemsSection(live, 'watch', '观察名单'));
    content.append(recItemsSection(live, 'risk', '风险名单'));
    content.append(recDqSection(live));
    content.append(recTrackingSection(live));
    /* 批次信息与免责声明一起沉到最底部，默认折叠 */
    content.append(recBatchInfoGroup(meta));
  }

  /* 副标题不再写「状态 ok」这种后台词：一眼给出推荐/观察/风险条数 */
  let navSub = '等待数据同步';
  if (rec) {
    const list = live ? live.items : [];
    const cnt = (st) => list.filter((x) => x.status === st).length;
    navSub = `${meta.run_date || '—'} 收盘 · ${cnt('recommended')} 推荐 · ${cnt('watch')} 观察 · ${cnt('risk')} 风险`;
  }
  wrap.append(navbar({
    title: '机会', large: '机会推荐',
    subtitle: navSub,
  }), scroll);
  wireNav(scroll);
  return wrap;
};

function kv(k, v) {
  return h('div', { class: 'kv' }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v == null ? '—' : String(v)));
}
/* 关联总数：导出包的 meta.counts 只带 links_own / links_ths，缺字段时回落到内存，
   都没有（例如 bundle 未加载完、又是老包）才显示「—」，避免把 14 条自有关联当成全量。 */
function linkTotal() {
  const mc = DB.meta && DB.meta.counts ? DB.meta.counts : {};
  const n = (mc.links_ths || 0) + (mc.links_own || 0);
  if (n) return n;
  return DB.links.length || null;
}

function countPending() {
  let n = 0;
  [...DB.notes.values()].forEach((x) => { if (x.review_status === 'pending') n++; });
  [...DB.events.values()].forEach((x) => { if (x.review_status === 'pending') n++; });
  [...DB.concepts.values()].forEach((x) => { if (x.review_status === 'pending') n++; });
  return n;
}

/* ------------------------------------------------------------ 详情视图 */
const DETAILS = {};

function detailShell({ title, right, hero, segs, segValue, onSeg, body, back }) {
  const segEl = segs ? h('div', { class: 'segbar seg-pin' }, seg(segs, segValue, onSeg)) : null;
  const scroll = h('div', { class: 'scroll' }, h('div', { class: 'content' }, hero, segEl, body));
  const nav = navbar({ title, left: { icon: 'back', label: '返回', onClick: back || pop }, right });
  const wrap = h('div', { class: 'pane-inner' }, nav, scroll);
  wireNav(scroll);
  return wrap;
}

/* tab 吸顶（v9.2）：tab 条在 .scroll 里直接 position: sticky; top: 0，
   贴在真正的滚动祖先上（父级 .pane-detail 的 transform 只影响 fixed，不影响 sticky）。
   不需要 JS 定位、不需要等高占位，切 tab 也不会跳动或双吸顶。 */

/* 概念详情 */
DETAILS.concept = (view) => {
  const c = getConcept(view.id);
  if (!c) return notFound('概念');
  const idx = thsIndexOfCid(c.id);
  const shardMeta = shardOfCid(c.id);
  const loaded = isShardLoaded(c.id);
  const links = linksOfCid(c.id);
  const order = { 核心: 0, 相关: 1, 边缘: 2 };
  links.sort((a, b) => (order[a.strength] ?? 3) - (order[b.strength] ?? 3) || (b.confidence || 0) - (a.confidence || 0));
  const segV = view.seg || 'stocks';
  const body = h('div');
  if (segV === 'stocks') {
    /* 趋势核心（v9.2 新规则）：按 core_rank 升序，逐只给区间涨幅与「行情可核」入口 */
    const trend = (IX.trendByCid.get(c.id) || []).slice().sort((a, b) => a.rank - b.rank);
    if (trend.length) {
      body.append(group(`趋势核心 · ${trend.length} 只（按区间涨幅排序）`, trend.map((x) => {
        const st = getStock(x.code);
        const isThsLeader = links.some((l) => l.code === x.code && l.strength === '核心');
        return row({
          title: `${esc(st ? st.name : x.code)} <span class="code">${esc(x.code)}</span>`,
          sub: `区间 ${rd(c.rally_start)}~${rd(c.rally_end)} · 区间涨幅 <span class="gain-inline">+${(Number(x.gain) * 100).toFixed(1)}%</span>`,
          right: h('span', { class: 'row-meta' },
            h('span', { class: 'badge trend' }, '趋势核心'),
            isThsLeader ? h('span', { class: 'badge rel' }, '同花顺龙头') : null,
            h('span', {
              class: 'iconbtn', role: 'button', tabindex: '0', 'data-act': 'audit',
              'aria-label': '行情可核', title: '行情可核',
              onClick: (e) => { e.stopPropagation(); rallyAuditSheet(c, x); },
            }, h('span', { class: 't3' }, '核')),
            h('span', { class: 'chev', html: I.chev })),
          onClick: () => push({ type: 'stock', code: x.code }),
        });
      })));
    }
    if (idx && !loaded) {
      /* 分片未加载：先用核心包里的索引展示成分股名单，同时后台拉取入选理由 */
      const st = shardMeta ? Shards.status.get(shardMeta.shard) : null;
      const coreSet = new Set((idx && idx.core) || []);
      /* v7 kernel 不再存 ths_index.codes（那是分片 links 的完整复制），
         分片未到时先铺 core 里的龙头股占位，其余等分片落地后由「已载入」分支铺全量 */
      const codes = (idx && idx.core) || [];
      const makeCoreRow = (code) => {
        const s = getStock(code);
        const isCore = coreSet.has(code);
        return row({
          title: `${esc(s ? s.name : code)} <span class="code">${esc(code)}</span>`,
          sub: s && s.industry ? esc(s.industry) : '',
          right: h('span', { class: 'row-meta' }, isCore ? strengthBadge('核心') : strengthBadge('相关'), h('span', { class: 'chev', html: I.chev })),
          onClick: () => push({ type: 'stock', code }),
        });
      };
      const totalN = (idx && idx.n) || codes.length;
      body.append(h('div', { class: 'banner' }, h('span', { class: 'ico', html: I.info }),
        h('span', null, !shardMeta
          ? '该板块内容未随同步落地，可先在设置里同步一次'
          : st === 'error'
            ? '入选理由加载失败，可点下方重试'
            : `正在载入该板块的入选理由与来源…（先显示 ${codes.length} 只龙头股，共 ${totalN} 只）`)));
      if (st === 'error' && shardMeta) {
        body.append(h('div', { class: 'btn-row' }, h('button', {
          class: 'btn small primary', onClick: async () => { await ensureShard(c.id, { force: true }); render(); },
        }, '重新加载')));
      }
      body.append(groupOrPaged(`相关股票 · ${codes.length}`, codes.length,
        { label: '添加', onClick: () => editLink({ concept: c.name }) },
        { make: (i) => makeCoreRow(codes[i]) }));
      if (!codes.length) body.append(emptyState('还没有关联股票', ''));
    } else {
      const makeLinkRow = (l) => {
        const s = getStock(l.code);
        return row({
          title: `${esc(s ? s.name : l.code)} <span class="code">${esc(l.code)}</span>`,
          /* 入选理由逐股特有（平均 118 字、最长 889 字），全铺会让单行高度不可控；
             默认 3 行，点「展开」才铺全文，DOM 与 layout 都省一截 */
          sub: l.basis
            ? `<span class="basis clamp3">${esc(l.basis)}</span><span class="basis-toggle basis-inline-toggle" role="button" tabindex="0">展开</span>`
            : (s && s.industry ? esc(s.industry) : ''),
          subCls: 'basis-cell',
          right: h('span', { class: 'row-meta' }, strengthBadge(l.strength),
            /* 外层 row 本身是 button，内层不能再嵌 button（HTML 规范禁止，部分引擎会自动闭合标签）；
               这里用 span 承载图标按钮语义，保留 32px 触控区与键盘激活 */
            h('span', {
              class: 'iconbtn', role: 'button', tabindex: '0', 'data-act': 'basis',
              'aria-label': '查看依据', title: '查看依据',
              onClick: (e) => { e.stopPropagation(); showLinkBasis(l); },
              onKeydown: (e) => {
                if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); showLinkBasis(l); }
              },
              html: I.info,
            }),
            h('span', { class: 'chev', html: I.chev })),
          onClick: () => push({ type: 'stock', code: l.code }),
        });
      };
      const total = idx && idx.n && idx.n > links.length ? idx.n : links.length;
      body.append(h('div', { class: 'chips' }, [
        { value: 'all', label: '全部' }, { value: 'core', label: '同花顺龙头' },
      ].map((o) => h('button', { class: `chip ${(view.only || 'all') === o.value ? 'on' : ''}`, onClick: () => { view.only = o.value; render(); } }, o.label))));
      const pool = view.only === 'core' ? links.filter((l) => l.strength === '核心') : links;
      body.append(groupOrPaged(`相关股票 · ${view.only === 'core' ? pool.length : total}`, pool.length,
        { label: '添加', onClick: () => editLink({ concept: c.name }) },
        { make: (i) => makeLinkRow(pool[i]) }));
      if (!links.length) body.append(emptyState('还没有关联股票', '点右上角添加，并写明关联依据'));
    }
    const rel = (IX.crelByCid.get(c.id) || []).map((r) => {
      const other = r.cid_a === c.id ? r.cid_b : r.cid_a;
      const oc = getConcept(other);
      return oc ? row({ title: esc(oc.name), sub: `${r.relation || '相关'}${r.note ? ' · ' + esc(r.note) : ''}`, onClick: () => push({ type: 'concept', id: oc.id }) }) : null;
    }).filter(Boolean);
    if (rel.length) body.append(group('相关概念', rel));
    const exC = excSection('entity', { cid: c.id });
    if (exC) body.append(exC);
  } else if (segV === 'timeline') {
    body.append(renderTimeline(timelineOf({ cid: c.id })));
  } else if (segV === 'views') {
    const vs = (IX.viewByCid.get(c.id) || []);
    body.append(group(`研究观点 · ${vs.length}`, vs.map(viewRow), { label: '添加', onClick: () => editView({ concept: c.name }) }));
    if (!vs.length) body.append(emptyState('还没有观点', ''));
  } else if (segV === 'excerpts') {
    const ex = excSection('entity', { cid: c.id });
    body.append(ex || emptyState('还没有资料原文摘录', ''));
  } else {
    body.append(group('基本信息', [
      infoRow('名称', c.name), infoRow('分类', c.category), infoRow('别名', c.alias),
      infoRow('关键词', c.keywords), infoRow('定义', c.definition, true), infoRow('产业链位置', c.chain_note, true),
      infoRow('热度', c.heat), infoRow('证据等级', EV_LABEL[c.evidence_level] || '事实'),
      infoRow('可信度', confText(c.confidence)), infoRow('核实状态', c.review_status === 'approved' ? '已核实' : '待核实'),
      infoRow('入库时间', dateTime(c.created_at)), infoRow('更新时间', dateTime(c.updated_at)),
    ]));
    if (idx) {
      const leaders = (c.ext && c.ext.leaders) ? Object.entries(c.ext.leaders) : [];
      body.append(group('同花顺板块', [
        infoRow('板块代码', c.ext?.board_code || '—', false, true),
        infoRow('成分股数', idx.n != null ? `${idx.n} 只` : '—'),
        infoRow('龙头股', leaders.length ? leaders.map(([code, name]) => `${name}(${code})`).join('、') : '—', true),
        infoRow('入选理由', loaded ? '已载入' : '未随本次同步落地（重新同步可补齐）'),
      ]));
    }
    const tags = tagsOf('concept', c.id);
    if (tags.length) body.append(group('标签', [h('div', { class: 'row' }, h('div', { class: 'tagrow' }, tags.map((t) => h('span', { class: 'tag' }, t))))]));
    const hist = DB.linkHistory.filter((x) => x.cid === c.id).slice(0, 30);
    if (hist.length) body.append(group('关联变化记录', hist.map((x) => row({
      title: `${esc(stockName(x.code))} · ${x.change_type === 'invalidate' ? '关联失效' : x.change_type === 'create' ? '新增关联' : '关联更新'}`,
      sub: `${x.strength || ''}${x.basis ? ' · ' + esc(x.basis) : ''} · ${dateTime(x.changed_at)}`,
      onClick: () => push({ type: 'stock', code: x.code }),
    }))));
  }
  const el = detailShell({
    title: c.name, back: view.from ? pop : pop,
    right: { icon: 'edit', label: '编辑', onClick: () => editConcept(c) },
    hero: h('div', { class: 'hero' },
      h('h2', null, c.name),
      h('div', { class: 'sub' }, h('span', { class: 'badge accent' }, c.category || '概念'), c.alias ? h('span', null, c.alias) : null, pendingBadge(c)),
      rallyHead(c),
      c.definition ? h('p', { class: 'desc' }, c.definition) : null),
    segs: [{ value: 'stocks', label: '股票' }, { value: 'timeline', label: '时间线' }, { value: 'views', label: '观点' }, { value: 'excerpts', label: '摘录' }, { value: 'info', label: '详情' }],
    segValue: segV, onSeg: (v) => { view.seg = v; render(); },
    body,
  });
  touchRecentCid(c.id);
  /* 首次打开该概念：后台拉取分片，完成后原地刷新 */
  if (shardMeta && !loaded && Shards.status.get(shardMeta.shard) !== 'error') {
    setTimeout(() => {
      ensureShard(c.id).then(() => {
        const top = State.stack[State.stack.length - 1];
        if (top && top.type === 'concept' && top.id === c.id) renderSafe();
      });
    }, 30);
  }
  return el;
};

/* 维度得分就地展开（v9.6）：展开状态跨 render 保留，key = 条目id|维度 */
const RecDimOpen = new Set();

function recDimRow(it, dim, d) {
  const key = `${it.id}|${dim}`;
  const open = RecDimOpen.has(key);
  const panel = h('div', { class: 'basis-panel', style: { display: open ? '' : 'none' } },
    h('div', { class: 'bp-meta' },
      h('span', { class: 't3' }, `得分 ${d && d.score != null ? Number(d.score).toFixed(1) : '—'}`),
      h('span', { class: 't3' }, `权重 ${d && d.weight != null ? pct(d.weight) : '—'}`)),
    h('div', { class: 'bp-text' }, (d && d.basis) || '该维度未提供依据'));
  const btn = h('button', {
    class: `basis-toggle ${open ? 'on' : ''}`, 'data-dim-toggle': '1',
    'aria-expanded': open ? 'true' : 'false',
    onClick: (e) => {
      e.stopPropagation();
      if (RecDimOpen.has(key)) RecDimOpen.delete(key); else RecDimOpen.add(key);
      render();
    },
  }, h('span', { class: 'bt-label' }, open ? '收起依据' : '展开依据'),
    h('span', { class: 'ico bt-chev', html: I.chev }));
  return h('div', { class: 'concept-block' },
    h('div', { class: 'row' },
      h('span', { class: 'grow' },
        h('span', { class: 't1' }, REC_DIM_LABEL[dim] || dim),
        h('span', { class: 't2' },
          `得分 ${d && d.score != null ? Number(d.score).toFixed(1) : '—'} · 权重 ${d && d.weight != null ? pct(d.weight) : '—'}`
          + (d && d.subs_total ? ` · 子项 ${d.subs_have != null ? d.subs_have : '—'}/${d.subs_total}` : ''))),
      btn),
    panel);
}

function recEvidenceRow(e) {
  const tr = e.raw_trace || null;
  const srcUrl = (tr && tr.source_url) || e.url || null;
  const openBtn = srcUrl ? h('div', { class: 'btn-row' }, h('button', {
    class: 'btn small', onClick: (ev) => { ev.stopPropagation(); openUrl(srcUrl); },
  }, tr && tr.has_body ? '查看来源原文' : '查看来源链接（未取得正文）')) : null;
  const head = h('div', { class: 'row' }, h('span', { class: 'grow' },
    h('span', { class: 't1' }, e.claim || '证据'),
    h('span', { class: 't2' }, [e.publisher, e.publish_date].filter(Boolean).join(' · '))));
  /* 正文定位：段落/字符偏移；没有正文的材料必须显式说明，不得伪装成完整证据 */
  const locParts = [];
  if (e.locator) locParts.push(e.locator);
  if (tr && tr.para_index != null) locParts.push(`第 ${tr.para_index} 段`);
  if (tr && tr.char_start != null) locParts.push(`字符 ${tr.char_start}–${tr.char_end ?? '—'}`);
  const panel = h('div', { class: 'basis-panel' },
    h('div', { class: 'bp-meta' },
      evBadge(e.evidence_level),
      e.credibility ? h('span', { class: 't3' }, `可信度 ${e.credibility}`) : null,
      e.publisher ? h('span', { class: 't3' }, `来源：${e.publisher}`) : null,
      e.publish_date ? h('span', { class: 't3' }, `发布 ${e.publish_date}`) : null,
      tr ? h('span', { class: 't3' }, `采集状态：${FETCH_STATE[tr.fetch_status] || tr.fetch_status || '未知'}`) : null),
    h('div', { class: 'bp-text' }, e.excerpt || '（无原文摘录）'),
    h('div', { class: 'bp-src' },
      locParts.length ? h('span', { class: 'bp-locator' }, `原文定位：${locParts.join(' · ')}`) : null,
      tr && tr.raw_item_id != null ? h('span', { class: 't3' }, `原始资料 #${tr.raw_item_id}`) : null,
      e.source_id != null ? h('span', { class: 't3' }, `来源编号 ${e.source_id}`) : null,
      tr && tr.has_body === false
        ? h('span', { class: 't3' }, '该材料未取得正文，只能作为线索，不得当作完整证据') : null),
    openBtn);
  return h('div', { class: 'concept-block' }, head, panel);
}

function recEvidenceBlock(evs) {
  const wrap = h('div');
  if (!evs || !evs.length) {
    wrap.append(group('证据链', [h('div', { class: 'hint', style: { padding: '0 16px 14px' } }, '无证据，未通过审核')]));
    return wrap;
  }
  const support = evs.filter((e) => e.stance !== 'counter');
  const counter = evs.filter((e) => e.stance === 'counter');
  wrap.append(support.length
    ? group(`支持证据 · ${support.length}`, support.map(recEvidenceRow))
    : recEmptyGroup('支持证据', '暂无支持证据'));
  wrap.append(counter.length
    ? group(`反对证据 · ${counter.length}`, counter.map(recEvidenceRow))
    : recEmptyGroup('反对证据', '暂无反对证据'));
  return wrap;
}

/* 推荐条目详情（v9.6）：评分明细可展开 + 结论字段 + 证据链支持/反对分列 */
DETAILS.recItem = (view) => {
  const rec = DB.rec;
  const it = rec && rec.items.find((x) => String(x.id) === String(view.id));
  if (!it) return notFound('推荐条目');
  const body = h('div');

  /* 评分明细：总分 / 覆盖度 + 各维度可展开 + 缺失维度显式列出 */
  const scoreObj = it.score && typeof it.score === 'object' ? it.score : {};
  const dimRows = Object.keys(scoreObj).map((dim) => recDimRow(it, dim, scoreObj[dim]));
  const scoreRows = [
    infoRow('总分', it.score_total != null ? Number(it.score_total).toFixed(1) : '—'),
    infoRow('覆盖度', it.coverage != null ? pct(it.coverage) : '—'),
    infoRow('证据完整度', it.confidence != null
      ? `${pct(it.confidence)}（衡量证据齐全程度，不是上涨概率）` : '—'),
    ...dimRows,
  ];
  if (Array.isArray(it.missing_dims) && it.missing_dims.length) {
    scoreRows.push(infoRow('数据缺失的维度',
      it.missing_dims.map((d) => REC_DIM_LABEL[d] || d).join('、')));
  }
  body.append(group('评分明细', scoreRows));

  /* 结论与跟踪字段；观察名单额外给等待条件，风险名单额外给风险原因 */
  const textRows = [
    infoRow('核心理由', it.thesis, true),
    infoRow('催化', it.catalyst, true),
    infoRow('实际业务关联', it.linkage, true),
    infoRow('基本面与行情依据', it.fundamentals, true),
    infoRow('主要风险', it.risks, true),
    infoRow('逻辑失效条件', it.invalidation, true),
    infoRow('后续观察指标', it.watch_indicators, true),
  ];
  if (it.status === 'watch') textRows.push(infoRow('等待条件', it.wait_condition, true));
  /* v9.7：分数够线但没自动找到反向证据的条目进推荐桶，review_status=pending，
     原因放在这里显式说明，避免「推荐了却什么都对不上」 */
  if (it.status === 'recommended' && it.review_status === 'pending' && it.wait_condition) {
    textRows.push(infoRow('待人工复核', it.wait_condition, true));
  }
  if (it.status === 'risk') textRows.push(infoRow('风险原因', it.risk_reason, true));
  body.append(group('结论与跟踪', textRows));

  /* 关联标的：可跳概念 / 股票详情 */
  if (Array.isArray(it.related) && it.related.length) {
    body.append(group('关联标的', it.related.map((r) => row({
      title: esc(r.name || r.ref_id || '关联'),
      sub: `${r.ref_type || ''}${r.ref_id ? ' · ' + r.ref_id : ''}`,
      onClick: () => {
        if (r.ref_type === 'stock' && getStock(r.ref_id)) push({ type: 'stock', code: r.ref_id });
        else if (r.ref_type === 'concept' && getConcept(r.ref_id)) push({ type: 'concept', id: r.ref_id });
      },
    }))));
  }

  /* 证据链：支持 / 反对分列；无证据显式提示 */
  body.append(recEvidenceBlock(rec.evidenceByItem.get(it.id) || []));

  return detailShell({
    title: it.name || '推荐条目',
    hero: h('div', { class: 'hero' },
      h('h2', null, it.name || '未命名'),
      h('div', { class: 'sub' },
        h('span', { class: 'badge accent' }, recItemBadge(it)),
        recReviewBadge(it.review_status),
        it.confidence != null && !isNaN(Number(it.confidence))
          ? h('span', null, `证据完整度 ${Math.round(Number(it.confidence) * 100)}%`) : null,
        it.score_total != null ? h('span', null, `总分 ${Number(it.score_total).toFixed(1)}`) : null),
      it.thesis ? h('p', { class: 'desc' }, it.thesis) : null),
    body,
  });
};

/* 产业趋势详情（v9.10）：趋势行可点开，给出证据构成 + 关联概念入口 */
const REC_TREND_KIND = {
  reports: '券商研报', news: '产业快讯', policy: '政策', policies: '政策',
  events: '库内事件', announcements: '公告', bids: '招投标', products: '产品进展',
};

function ixCount(map, key) {
  if (!map || key == null) return 0;
  const a = map.get(key);
  if (a && a.length) return a.length;
  const b = map.get(Number(key));
  return b ? b.length : 0;
}

DETAILS.recTrend = (view) => {
  const rec = DB.rec;
  const list = (rec && rec.trends) || [];
  const key = String(view.id);
  const t = list.find((x) => x && String(x.id) === key)
    || list[Number(key.replace(/^i/, ''))]
    || null;
  if (!t) return notFound('产业趋势');
  const cid = t.cid != null ? t.cid : null;
  const c = cid != null ? getConcept(cid) : null;
  const n = t.hits != null ? Number(t.hits)
    : (Array.isArray(t.evidence_ids) ? t.evidence_ids.length : 0);
  const kinds = Array.isArray(t.kinds) ? t.kinds.map((k) => REC_TREND_KIND[k] || k) : [];
  const body = h('div');

  body.append(group('趋势概况', [
    infoRow('证据条数', `${n} 条`),
    infoRow('来源构成', t.source || '—', true),
    infoRow('影响路径', t.impact_path || '—', true),
    infoRow('持续性判断', t.sustainability || '—'),
    t.span_days != null ? infoRow('统计窗口', `近 ${t.span_days} 天内命中`) : null,
    kinds.length ? infoRow('证据类型', kinds.join('、'), true) : null,
  ].filter(Boolean)));

  if (cid != null) {
    body.append(group('关联概念', [row({
      title: esc(c ? (c.name || '概念') : `概念 ${cid}`),
      sub: c ? `概念编号 ${cid}` : `概念编号 ${cid} · 本机尚未加载该概念`,
      right: h('span', { class: 'row-meta' }, h('span', { class: 't3' }, `成分 ${ixCount(IX.linksByCid, cid)} 只`)),
      onClick: c ? () => push({ type: 'concept', id: cid }) : null,
    })]));
    body.append(group('概念的库内数据', [
      infoRow('成分股', `${ixCount(IX.linksByCid, cid)} 只`),
      infoRow('关联研报', `${ixCount(IX.reportByCid, cid)} 篇`),
      infoRow('资料提及', `${ixCount(IX.noteByCid, cid)} 条`),
      infoRow('库内事件', `${ixCount(IX.eventByCid, cid)} 条`),
    ]));
  } else {
    body.append(recEmptyGroup('关联概念', '该趋势未关联到库内概念，无法继续下钻'));
  }

  body.append(group('口径说明', [
    h('div', { class: 'hint', style: { padding: '2px 16px 14px' } },
      '证据条数是该概念在统计窗口内命中的研报 / 产业快讯 / 库内事件条数，衡量信息来源厚度，不是上涨概率，也不等于相关公司一定受益。'),
  ]));

  return detailShell({
    title: t.title || t.name || '产业趋势',
    hero: h('div', { class: 'hero' },
      h('h2', null, t.title || t.name || '未命名趋势'),
      h('div', { class: 'sub' },
        h('span', { class: 'badge accent' }, `${n} 条证据`),
        t.sustainability ? h('span', null, t.sustainability) : null,
        c ? h('span', null, `概念 ${c.name}`) : null),
      t.impact_path ? h('p', { class: 'desc' }, t.impact_path) : null),
    body,
  });
};

/* ============================================================ 银行股息分析（v9.12）
   数据段 DB.bankDiv 随 docs 包下发（tools/export_mobile.py · bank_div_payload）：
     { as_of, div_as_of, months:[YYYY-MM], banks:[{code,name,board,close,pct,pe,dy,dy_status,mcap,
       turnover,adj[],pe_s[],dy_s[],profile}], note }
   adj / pe_s / dy_s 与 months 等长，缺失为 null（不补 0）。
   口径：现货取 quotes_daily 与 dividend_ttm；月度股价 = 腾讯月K加性前复权，整体平移至正区间；
   月度 PE / 股息率 = 按当前 PE-TTM 与 TTM 股息率锚定不复权价估算，仅供看趋势，不参与评分。 */
const BD_BOARD_ORDER = ['国有大行', '股份制银行', '城商行', '农商行'];
const BD_BOARD_COLOR = { 国有大行: '#D9A93C', 股份制银行: '#5B8DEF', 城商行: '#2FB8B0', 农商行: '#9A75E8' };
const BD_PALETTE = ['#E07B72', '#D9A93C', '#2FB8B0', '#9A75E8', '#5B8DEF', '#DB79AE', '#7FBF63', '#3FB2C9',
  '#A98BE0', '#DE915B', '#3F8FE0', '#A7BF4F', '#D6A038', '#6FB85E', '#6B7FE0', '#D46AA0', '#2FB8B0',
  '#DE9A8E', '#9CB841', '#8B63D0'];
const BD_RANGE_OPTS = [{ value: 'all', label: '全部' }, { value: '10y', label: '近10年' },
  { value: '5y', label: '近5年' }, { value: '3y', label: '近3年' }];

function bdFmt(v, d = 2) {
  if (v == null || v === '' || isNaN(Number(v))) return '—';
  return Number(v).toFixed(d);
}
function bdCap(yi) {
  if (yi == null || isNaN(Number(yi))) return '—';
  const v = Number(yi);
  return v >= 10000 ? (v / 10000).toFixed(2) + '万亿' : Math.round(v) + '亿';
}
function bdNiceStep(raw) {
  if (!(raw > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  const nf = f <= 1 ? 1 : f <= 1.5 ? 1.5 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 3 ? 3 : f <= 5 ? 5 : 10;
  return nf * p;
}
function bdMedian(list) {
  const a = (list || []).filter((v) => v != null && !isNaN(v)).slice().sort((x, y) => x - y);
  const n = a.length;
  if (!n) return null;
  return n % 2 ? a[(n - 1) / 2] : (a[n / 2 - 1] + a[n / 2]) / 2;
}
/* 时间窗起点下标：'all' | '10y' | '5y' | '3y'（按最后一个月往前推整年，字符串比较即可） */
function bdCutIndex(months, range) {
  if (range === 'all' || !months.length) return 0;
  const yrs = range === '10y' ? 10 : range === '5y' ? 5 : 3;
  const last = months[months.length - 1];
  const cut = String(Number(last.slice(0, 4)) - yrs) + last.slice(4, 8);
  let i = 0;
  while (i < months.length && months[i] < cut) i++;
  return Math.min(i, Math.max(0, months.length - 1));
}
function bdPills(opts, value, onChange) {
  const el = h('div', { class: 'bd-pills' });
  opts.forEach((o) => el.append(h('button', {
    class: `bd-pill ${o.value === value ? 'on' : ''}`,
    onClick: () => { if (o.value !== value) onChange(o.value); },
  }, o.label)));
  return el;
}

/* 轻量 SVG 折线图（v9.12）：不引第三方库。viewBox 360 宽自适应，单指按住/滑动出十字线 + 数值浮层。
   spec: { labels, series:[{name,color,data,w,dash}], height, yFmt, fmt, area, dot, emptyText } */
function bdChart(spec) {
  const labels = spec.labels || [];
  const series = (spec.series || []).filter((s) => s && Array.isArray(s.data));
  const n = labels.length;
  const W = 360, H = spec.height || 212;
  const PL = 44, PR = 10, PT = 10, PB = 22;
  const isNum = (v) => v != null && !isNaN(v);
  let lo = Infinity, hi = -Infinity;
  series.forEach((s) => {
    for (let i = 0; i < n; i++) {
      const v = s.data[i];
      if (isNum(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
    }
  });
  if (!n || !isFinite(lo)) return h('div', { class: 'bd-empty' }, spec.emptyText || '所选区间暂无可用数据');
  const dataMin = lo;
  if (hi - lo < 1e-9) { const pad = Math.abs(hi) * 0.05 || 1; lo -= pad; hi += pad; }
  const span = hi - lo;
  const step = bdNiceStep((span * 1.08) / 4);
  let y0 = Math.floor((lo - span * 0.04) / step) * step;
  const y1 = Math.ceil((hi + span * 0.04) / step) * step;
  if (dataMin >= 0 && y0 < 0) y0 = 0;      /* 数据全为正时不留负坐标区，避免图被压在底边 */
  const nt = Math.max(1, Math.round((y1 - y0) / step));
  const ticks = [];
  for (let k = 0; k <= nt; k++) ticks.push(y0 + k * step);
  const X = (i) => (n === 1 ? (PL + (W - PR)) / 2 : PL + (i * (W - PL - PR)) / (n - 1));
  const Y = (v) => PT + ((y1 - v) / (y1 - y0)) * (H - PT - PB);
  const yFmt = spec.yFmt || ((v) => (Math.abs(v) >= 100 ? String(Math.round(v)) : String(+v.toFixed(1))));
  const xFmt = spec.xFmt || ((s) => String(s).slice(2, 7));
  let g = '';
  ticks.forEach((v) => {
    const y = Y(v);
    if (y < PT - 0.5 || y > H - PB + 0.5) return;
    g += `<line class="bd-grid" x1="${PL}" y1="${y.toFixed(1)}" x2="${W - PR}" y2="${y.toFixed(1)}" vector-effect="non-scaling-stroke"/>`;
    g += `<text class="bd-tick" x="${PL - 5}" y="${(y + 3.2).toFixed(1)}" text-anchor="end">${esc(yFmt(v))}</text>`;
  });
  const nx = Math.min(4, n);
  const seen = new Set();
  for (let k = 0; k < nx; k++) {
    const i = nx === 1 ? 0 : Math.round((k * (n - 1)) / (nx - 1));
    if (seen.has(i)) continue;
    seen.add(i);
    const anchor = k === 0 ? 'start' : k === nx - 1 ? 'end' : 'middle';
    g += `<text class="bd-tick" x="${X(i).toFixed(1)}" y="${H - 5}" text-anchor="${anchor}">${esc(xFmt(labels[i]))}</text>`;
  }
  series.forEach((s) => {
    let d = '', pen = false, lastI = -1, firstI = -1;
    for (let i = 0; i < n; i++) {
      const v = s.data[i];
      if (!isNum(v)) { pen = false; continue; }
      if (firstI < 0) firstI = i;
      d += (pen ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1);
      pen = true; lastI = i;
    }
    if (!d) return;
    if (spec.area && series.length === 1 && firstI >= 0 && lastI > firstI) {
      const base = (H - PB).toFixed(1);
      const area = d + `L${X(lastI).toFixed(1)} ${base}L${X(firstI).toFixed(1)} ${base}Z`;
      g += `<path d="${area}" fill="${s.color}" fill-opacity="0.10" stroke="none"/>`;
    }
    g += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="${s.w || 1.6}" stroke-linejoin="round" stroke-linecap="round"${s.dash ? ` stroke-dasharray="${s.dash}"` : ''} vector-effect="non-scaling-stroke"/>`;
    if (spec.dot && lastI >= 0) g += `<circle cx="${X(lastI).toFixed(1)}" cy="${Y(s.data[lastI]).toFixed(1)}" r="3" fill="${s.color}"/>`;
  });
  const wrap = h('div', { class: 'bd-chart', html: `<svg viewBox="0 0 ${W} ${H}" width="100%" preserveAspectRatio="xMidYMid meet" role="img">${g}<line class="bd-cross" x1="0" y1="${PT}" x2="0" y2="${H - PB}" style="display:none" vector-effect="non-scaling-stroke"/></svg>` });
  const tip = h('div', { class: 'bd-tip', style: { display: 'none' } });
  wrap.append(tip);
  const cross = wrap.querySelector('.bd-cross');
  const fmt = spec.fmt || ((v) => bdFmt(v, 2));
  const showAt = (i) => {
    const x = X(i);
    cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.style.display = '';
    const rows = [];
    series.forEach((s) => { const v = s.data[i]; if (isNum(v)) rows.push({ name: s.name || '', color: s.color, v: Number(v) }); });
    rows.sort((a, b) => b.v - a.v);
    const top = rows.slice(0, 8);
    let html = `<div class="bd-tip-h">${esc(labels[i])}</div>`;
    top.forEach((r) => {
      html += `<div class="bd-tip-r"><i style="background:${r.color}"></i><span>${esc(r.name)}</span><b>${esc(fmt(r.v))}</b></div>`;
    });
    if (rows.length > top.length) html += `<div class="bd-tip-more">其余 ${rows.length - top.length} 条未列出</div>`;
    tip.innerHTML = html;
    tip.style.display = '';
    const ww = wrap.clientWidth || W, tw = tip.offsetWidth || 140;
    const xpx = (x / W) * ww;
    let left = xpx + 10;
    if (left + tw > ww - 4) left = xpx - 10 - tw;
    tip.style.left = Math.max(4, left) + 'px';
  };
  const hide = () => { cross.style.display = 'none'; tip.style.display = 'none'; };
  const idxOf = (clientX) => {
    const rect = wrap.getBoundingClientRect();
    if (!rect.width) return -1;
    const px = ((clientX - rect.left) / rect.width) * W;
    const spanX = (W - PL - PR) / Math.max(1, n - 1);
    return Math.max(0, Math.min(n - 1, Math.round((px - PL) / spanX)));
  };
  wrap.addEventListener('pointerdown', (e) => { const i = idxOf(e.clientX); if (i >= 0) showAt(i); });
  wrap.addEventListener('pointermove', (e) => { if (e.pointerType === 'mouse') { const i = idxOf(e.clientX); if (i >= 0) showAt(i); } });
  wrap.addEventListener('pointerleave', hide);
  return wrap;
}

/* 机会页顶部入口窄卡片（v9.12） */
function bankDivEntryCard() {
  const bd = DB.bankDiv;
  const banks = bd && Array.isArray(bd.banks) ? bd.banks : [];
  const dys = banks.map((b) => b.dy).filter((v) => v != null);
  const sub = banks.length
    ? `${banks.length} 家上市银行 · 股息率中位数 ${bdFmt(bdMedian(dys))}%`
    : '同步最新数据包后可用';
  return h('button', {
    class: 'bd-entry', disabled: banks.length ? null : true,
    onClick: banks.length ? () => push({ type: 'bankDiv', topScroll: true }) : null,
  },
    h('span', { class: 'bd-entry-ico', html: I.bank }),
    h('span', { class: 'bd-entry-main' },
      h('span', { class: 'bd-entry-title' }, '银行股息分析'),
      h('span', { class: 'bd-entry-sub' }, sub)),
    h('span', { class: 'chev', html: I.chev }));
}

/* 银行股息分析 · 主页面 */
DETAILS.bankDiv = () => {
  const bd = DB.bankDiv;
  if (!bd || !Array.isArray(bd.banks) || !bd.banks.length) return notFound('银行股息分析');
  const months = Array.isArray(bd.months) ? bd.months : [];
  const banks = bd.banks;
  const asOf = bd.as_of || '—';
  const divAsOf = bd.div_as_of || '—';
  const body = h('div');

  /* ---- 概览指标（库内可算项；PB 未入库不展示） ---- */
  const pes = banks.map((b) => b.pe).filter((v) => v != null && v > 0);
  const avgPe = pes.length ? pes.reduce((a, c) => a + c, 0) / pes.length : null;
  const dys = banks.map((b) => b.dy).filter((v) => v != null);
  const medDy = bdMedian(dys);
  const avgDy = dys.length ? dys.reduce((a, c) => a + c, 0) / dys.length : null;
  const upN = banks.filter((b) => b.pct > 0).length;
  const downN = banks.filter((b) => b.pct < 0).length;
  const flatN = banks.length - upN - downN;
  const capSum = banks.reduce((a, b) => a + (b.mcap || 0), 0);
  const topDy = banks.filter((b) => b.dy != null).sort((a, b) => b.dy - a.dy)[0] || null;
  const boardMix = BD_BOARD_ORDER.map((bn) => `${bn.replace('银行', '')}${banks.filter((b) => b.board === bn).length}`).join(' · ');
  const cell = (k, v, unit, extra) => h('div', { class: 'kv' },
    h('div', { class: 'k' }, k),
    h('div', { class: 'v' }, v, unit ? h('small', null, unit) : null),
    extra ? h('div', { class: 'bd-kv-sub' }, extra) : null);
  body.append(h('div', { class: 'kv-grid' },
    cell('银行家数', String(banks.length), '家', boardMix),
    cell('平均市盈率 PE', bdFmt(avgPe), '倍', `TTM 口径 · ${pes.length} 家算术平均`),
    cell('股息率中位数', bdFmt(medDy), '%', `均值 ${bdFmt(avgDy)}% · TTM 口径`),
    cell('当日涨 / 跌', `${upN} / ${downN}`, '家', flatN ? `平盘 ${flatN} 家` : '平盘 0 家'),
    cell('总市值合计', (capSum / 10000).toFixed(2), '万亿元', `截至 ${asOf} 收盘`),
    cell('股息率最高', topDy ? bdFmt(topDy.dy) + '%' : '—', '', topDy ? `${topDy.name} · ${topDy.board}` : '—')
  ));

  /* ---- 全市场汇总折线图 ---- */
  const sumSt = { metric: 'price', mode: 'avg', board: 'all', range: 'all', norm: true };
  const sumCtl = h('div', { class: 'bd-ctls' });
  const sumLegend = h('div', { class: 'bd-legend' });
  const sumChartBox = h('div');
  const sumNote = h('div', { class: 'bd-chart-note' });
  const sumHeadSub = h('span', { class: 'bd-card-s' });
  const drawSummary = () => {
    const m = sumSt.metric;
    const s0 = bdCutIndex(months, sumSt.range);
    const labels = months.slice(s0);
    const bSeries = (b) => {
      const raw = m === 'price' ? b.adj : m === 'pe' ? b.pe_s : b.dy_s;
      const arr = (raw || []).slice(s0);
      if (m === 'price' && sumSt.norm) {
        const base = arr.find((v) => v != null && v > 0);
        return arr.map((v) => (v != null && base ? (v / base) * 100 : null));
      }
      return arr;
    };
    const avgOf = (list) => {
      const sum = new Array(labels.length).fill(0), cnt = new Array(labels.length).fill(0);
      list.forEach((b) => {
        const a = bSeries(b);
        for (let i = 0; i < a.length && i < labels.length; i++) {
          const v = a[i];
          if (v != null) { sum[i] += v; cnt[i] += 1; }
        }
      });
      return sum.map((s, i) => (cnt[i] ? s / cnt[i] : null));
    };
    const scope = banks.filter((b) => sumSt.board === 'all' || b.board === sumSt.board);
    const series = [];
    if (sumSt.mode === 'avg') {
      if (sumSt.board === 'all') {
        BD_BOARD_ORDER.forEach((bn) => {
          const l = banks.filter((b) => b.board === bn);
          if (l.length) series.push({ name: `${bn}均值`, color: BD_BOARD_COLOR[bn], data: avgOf(l), w: 2 });
        });
        series.push({ name: '全部银行均值', color: '#8E8E93', data: avgOf(banks), w: 2 });
      } else {
        series.push({ name: `${sumSt.board}均值`, color: BD_BOARD_COLOR[sumSt.board] || '#5B8DEF', data: avgOf(scope), w: 2.4 });
        series.push({ name: '全部银行均值', color: '#8E8E93', data: avgOf(banks), w: 1.4, dash: '4 3' });
      }
    } else {
      scope.forEach((b, i) => series.push({
        name: b.name, color: BD_PALETTE[i % BD_PALETTE.length], data: bSeries(b), w: 1.1 }));
    }
    const fmt = m === 'price'
      ? (sumSt.norm ? (v) => v.toFixed(1) : (v) => v.toFixed(2) + ' 元')
      : m === 'pe' ? (v) => v.toFixed(2) + ' 倍' : (v) => v.toFixed(2) + '%';
    const yFmt = m === 'dy' ? (v) => v.toFixed(1) + '%' : (v) => (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));

    const row2 = [bdPills([{ value: 'avg', label: '板块均值' }, { value: 'all', label: '全部个股' }],
      sumSt.mode, (v) => { sumSt.mode = v; drawSummary(); })];
    if (m === 'price') {
      row2.push(bdPills([{ value: 'norm', label: '归一 100' }, { value: 'raw', label: '原价 元' }],
        sumSt.norm ? 'norm' : 'raw', (v) => { sumSt.norm = v === 'norm'; drawSummary(); }));
    }
    sumCtl.replaceChildren(
      bdPills([{ value: 'price', label: '股价' }, { value: 'pe', label: '市盈率 PE' }, { value: 'dy', label: '股息率' }],
        m, (v) => { sumSt.metric = v; drawSummary(); }),
      h('div', { class: 'bd-pill-row' }, row2),
      bdPills([{ value: 'all', label: '全部板块' }].concat(BD_BOARD_ORDER.map((x) => ({ value: x, label: x.replace('股份制银行', '股份制') }))),
        sumSt.board, (v) => { sumSt.board = v; drawSummary(); }),
      bdPills(BD_RANGE_OPTS, sumSt.range, (v) => { sumSt.range = v; drawSummary(); }));
    sumLegend.replaceChildren();
    if (sumSt.mode === 'avg') {
      series.forEach((s) => sumLegend.append(h('span', null, h('i', { style: { background: s.color } }), s.name)));
    }
    sumChartBox.replaceChildren(bdChart({ labels, series, height: 214, yFmt, fmt }));
    sumHeadSub.textContent = `${labels[0] || ''} ~ ${labels[labels.length - 1] || ''} · ${labels.length} 个月`;
    sumNote.textContent = (sumSt.mode === 'all'
      ? `共 ${series.length} 条个股曲线，点按图表查看当月数值。`
      : '板块均值为成分银行等权平均，点按图表查看当月数值。')
      + (m === 'price'
        ? (sumSt.norm ? ' 股价为前复权价，按所选区间首月归一为 100。' : ' 股价为前复权价（整体平移至正区间），单位元。')
        : ' 月度 PE / 股息率为估算值，仅看趋势。');
  };
  drawSummary();
  body.append(h('div', { class: 'bd-card' },
    h('div', { class: 'bd-card-h' }, h('span', { class: 'bd-card-t' }, '全市场汇总折线图'), sumHeadSub),
    sumCtl, sumLegend, sumChartBox, sumNote));

  /* ---- 个股列表（点开看个股折线图 + 简介） ---- */
  const listSt = { sort: 'dy' };
  const sortDefs = [
    { value: 'dy', label: '股息率 高→低', get: (b) => b.dy, dir: -1 },
    { value: 'pe', label: '市盈率 低→高', get: (b) => b.pe, dir: 1 },
    { value: 'mcap', label: '市值 大→小', get: (b) => b.mcap, dir: -1 },
    { value: 'pct', label: '当日涨跌 高→低', get: (b) => b.pct, dir: -1 },
  ];
  const listWrap = h('div');
  const drawList = () => {
    const def = sortDefs.find((d) => d.value === listSt.sort) || sortDefs[0];
    const arr = banks.slice().sort((a, b) => {
      const va = def.get(a), vb = def.get(b);
      if (va == null && vb == null) return a.code < b.code ? -1 : 1;
      if (va == null) return 1;
      if (vb == null) return -1;
      return def.dir * (va - vb) || (a.code < b.code ? -1 : 1);
    });
    const ctl = h('div', { class: 'bd-ctls bd-list-ctl' },
      bdPills(sortDefs.map((d) => ({ value: d.value, label: d.label })), listSt.sort,
        (v) => { listSt.sort = v; drawList(); }));
    const list = group(`个股折线图 · 股票简介（${banks.length} 家）`, arr.map((b) => row({
      title: `${esc(b.name)} <span class="code">${esc(b.code)}</span>`,
      sub: `${esc(String(b.board || '—').replace('股份制银行', '股份制'))}·PE ${bdFmt(b.pe)}·股息率 ${b.dy != null ? bdFmt(b.dy) + '%' : '—'}`,
      right: h('span', { class: 'bd-row-r' },
        h('span', { class: 'bd-row-px' }, bdFmt(b.close)),
        pctEl(b.pct),
        h('span', { class: 'bd-row-cap' }, bdCap(b.mcap))),
      onClick: () => push({ type: 'bankItem', code: b.code, topScroll: true }),
      subCls: '',
    })));
    listWrap.replaceChildren(ctl, list);
  };
  drawList();
  body.append(listWrap);

  /* ---- 口径说明 ---- */
  body.append(group('数据来源与口径', [
    infoRow('行情截止', `${asOf} 收盘（quotes_daily）`),
    infoRow('股息率截止', `${divAsOf}（dividend_ttm · 自算 TTM）`),
    infoRow('股价序列', '腾讯财经月 K，2007-01 起，前复权。腾讯的加性前复权会让长期高分红银行的早期价格为负，页面把整条序列平移一个常数使其落在正区间（不改变相对涨跌），不代表当时实际成交价。', true),
    infoRow('月度 PE / 股息率', '无公开逐月历史，按当前 PE-TTM、当前 TTM 股息率锚定不复权价估算：PE_t = PE_now × 不复权价_t ÷ 现价；股息率_t = 股息率_now × 现价 ÷ 不复权价_t。仅供看趋势，不参与任何评分。', true),
    infoRow('市净率 PB', '主库未入库 PB 字段，本页不展示。'),
    infoRow('提示', bd.note || '数据仅供研究参考，不构成投资建议。', true),
  ]));

  const hero = h('div', { class: 'hero' },
    h('h2', null, '银行股息分析'),
    h('div', { class: 'sub' },
      h('span', { class: 'badge accent' }, `${banks.length} 家上市银行`),
      h('span', null, `行情截至 ${asOf}`),
      h('span', null, `股息率截至 ${divAsOf}`)),
    h('p', { class: 'desc' }, '全市场汇总走势（股价 / 市盈率 / 股息率）与每家银行的个股月度折线、实控人与业务简介。'));

  return detailShell({ title: '银行股息分析', hero, body });
};

/* 银行股息分析 · 个股页：个股折线图 + 简介 */
DETAILS.bankItem = (view) => {
  const bd = DB.bankDiv;
  const b = bd && Array.isArray(bd.banks) ? bd.banks.find((x) => x.code === view.code) : null;
  if (!b) return notFound('银行');
  const months = Array.isArray(bd.months) ? bd.months : [];
  const body = h('div');
  const st = { metric: 'price', range: 'all' };

  const dyCell = b.dy != null
    ? h('div', { class: 'v' }, bdFmt(b.dy), h('small', null, '%'))
    : h('div', { class: 'v' }, '—', h('small', null, 'TTM 分红数据不完整'));
  body.append(h('div', { class: 'kv-grid' },
    h('div', { class: 'kv' }, h('div', { class: 'k' }, '收盘'), h('div', { class: 'v' }, bdFmt(b.close))),
    h('div', { class: 'kv' }, h('div', { class: 'k' }, '涨跌幅'), h('div', { class: 'v' }, pctEl(b.pct))),
    h('div', { class: 'kv' }, h('div', { class: 'k' }, 'PE(TTM)'), h('div', { class: 'v' }, bdFmt(b.pe), h('small', null, '倍'))),
    h('div', { class: 'kv' }, h('div', { class: 'k' }, '股息率(TTM)'), dyCell),
    h('div', { class: 'kv' }, h('div', { class: 'k' }, '总市值'),
      b.mcap == null ? h('div', { class: 'v' }, '—')
        : (b.mcap >= 10000
          ? h('div', { class: 'v' }, (b.mcap / 10000).toFixed(2), h('small', null, '万亿元'))
          : h('div', { class: 'v' }, String(Math.round(b.mcap)), h('small', null, '亿元')))),
    h('div', { class: 'kv' }, h('div', { class: 'k' }, '换手率'),
      h('div', { class: 'v' }, b.turnover != null ? bdFmt(b.turnover) + '%' : '—'))
  ));

  /* ---- 个股折线图 ---- */
  const ctl = h('div', { class: 'bd-ctls' });
  const chartBox = h('div');
  const statLine = h('div', { class: 'bd-stat-line' });
  const foot = h('div', { class: 'bd-chart-note' });
  const headSub = h('span', { class: 'bd-card-s' });
  const draw = () => {
    const m = st.metric;
    const s0 = bdCutIndex(months, st.range);
    let labels = months.slice(s0);
    let raw = ((m === 'price' ? b.adj : m === 'pe' ? b.pe_s : b.dy_s) || []).slice(s0);
    /* 晚上市银行前段没有数据：从第一个有效月开始画，避免左侧大片空白 */
    const firstOk = raw.findIndex((v) => v != null);
    if (firstOk > 0) { labels = labels.slice(firstOk); raw = raw.slice(firstOk); }
    const color = m === 'price' ? '#5B8DEF' : m === 'pe' ? '#D9A93C' : '#2FB8B0';
    const fmt = m === 'price' ? (v) => v.toFixed(2) + ' 元' : m === 'pe' ? (v) => v.toFixed(2) + ' 倍' : (v) => v.toFixed(2) + '%';
    const yFmt = (v) => (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));
    ctl.replaceChildren(
      bdPills([{ value: 'price', label: '股价(复权)' }, { value: 'pe', label: '市盈率(估)' }, { value: 'dy', label: '股息率(估)' }],
        m, (v) => { st.metric = v; draw(); }),
      bdPills(BD_RANGE_OPTS, st.range, (v) => { st.range = v; draw(); }));
    chartBox.replaceChildren(bdChart({
      labels, series: [{ name: b.name, color, data: raw, w: 2 }], height: 220, yFmt, fmt, area: true, dot: true,
    }));
    headSub.textContent = `${labels[0] || ''} ~ ${labels[labels.length - 1] || ''} · ${labels.length} 个月`;
    let fi = -1, li = -1;
    for (let i = 0; i < raw.length; i++) if (raw[i] != null) { if (fi < 0) fi = i; li = i; }
    statLine.replaceChildren();
    if (fi >= 0 && li >= 0) {
      const a = raw[fi], z = raw[li];
      const u = m === 'price' ? ' 元' : m === 'pe' ? ' 倍' : '%';
      let chg = '';
      if (m === 'price' && a) chg = `区间 ${z >= a ? '+' : ''}${(((z - a) / a) * 100).toFixed(1)}%`;
      else if (m === 'dy') chg = `变动 ${z - a >= 0 ? '+' : ''}${(z - a).toFixed(2)} 个百分点`;
      statLine.append(
        h('span', null, '首 ', h('b', null, a.toFixed(2) + u), ` ${labels[fi]}`),
        h('span', null, '末 ', h('b', null, z.toFixed(2) + u), ` ${labels[li]}`),
        chg ? h('span', null, chg) : null);
    }
    foot.textContent = m === 'price'
      ? '前复权价（整体平移至正区间），只反映相对走势；不复权价另存库内。'
      : m === 'pe' ? '估算值：PE_now × 不复权价 ÷ 现价，仅看趋势。'
        : '估算值：股息率_now × 现价 ÷ 不复权价，仅看趋势。';
  };
  draw();
  body.append(h('div', { class: 'bd-card' },
    h('div', { class: 'bd-card-h' }, h('span', { class: 'bd-card-t' }, '月度走势'), headSub),
    ctl, chartBox, statLine, foot));

  /* ---- 股票简介 ---- */
  const p = b.profile;
  const profHead = (sub) => h('div', { class: 'group-head' }, h('span', null, '股票简介'),
    sub ? h('span', { class: 't3' }, sub) : null);
  if (!p) {
    body.append(h('div', { class: 'group' }, profHead(''),
      h('div', { class: 'card' }, h('div', { class: 'empty', style: { padding: '26px 20px' } },
        h('h3', null, '该行暂无简介数据')))));
  } else {
    const pcard = h('div', { class: 'card' });
    pcard.append(infoRow('实际控制人', p.controller || '—', true));
    pcard.append(infoRow('未来两年净利增速均值', p.growth || '—'));
    pcard.append(infoRow('机构目标价', p.target || '—'));
    const block = (label, arr, cls) => {
      if (!Array.isArray(arr) || !arr.length) return;
      pcard.append(h('div', { class: 'bd-prof-k' }, label));
      pcard.append(h('ul', { class: `bd-prof-list ${cls}` }, arr.map((x) => h('li', null, String(x)))));
    };
    block('业务亮点', p.highlights, 'good');
    block('业务风险', p.risks, 'bad');
    pcard.append(infoRow('资料来源', p.source || '—', true));
    if (p.url) {
      pcard.append(row({ title: '查看原始来源', sub: esc(p.url), subCls: 'ellipsis', onClick: () => openUrl(p.url) }));
    }
    pcard.append(infoRow('资料截至', p.as_of || '—'));
    body.append(h('div', { class: 'group' }, profHead(p.as_of ? `截至 ${p.as_of}` : ''), pcard));
  }
  body.append(h('div', { class: 'hint', style: { padding: '0 var(--gutter) 14px' } },
    '简介整理自公开资料（见上方来源），盈利预测与目标价为机构口径，随研报更新，仅供参考，不构成投资建议。'));

  if (getStock(b.code)) {
    body.append(h('div', { class: 'btn-row' },
      h('button', { class: 'btn', onClick: () => push({ type: 'stock', code: b.code }) }, '查看个股详情（行情 / 研报 / 关联）')));
  }

  const hero = h('div', { class: 'hero' },
    h('h2', null, b.name),
    h('div', { class: 'sub' },
      h('span', { class: 'code' }, b.code),
      h('span', { class: 'badge accent' }, b.board || '银行'),
      h('span', null, `行情截至 ${bd.as_of || '—'}`)));

  return detailShell({ title: b.name, hero, body });
};

/* 龙虎榜明细：买卖前五营业部 */
function lhbSheet(x) {
  /* null = 源头未给出明细（未知）；[] = 源头确认没有 → 两者文案不同，不能都说「未获取」 */
  const seatRows = (list, side) => {
    if (!Array.isArray(list)) return [h('div', { class: 'hint' }, '该席位明细未获取')];
    if (!list.length) return [h('div', { class: 'hint' }, '源头确认为空')];
    return list.map((s) => row({
      title: esc(String(s.name || s.OPERATEDEPT_NAME || '—')),
      right: h('span', { class: 'row-meta' }, h('span', { class: 't3 num' }, moneyText(s.amt != null ? s.amt : s.BUY || s.SELL))),
    }));
  };
  const body = h('div', null,
    group('上榜信息', [
      infoRow('日期', x.date),
      infoRow('代码 / 名称', `${x.code} ${x.name || ''}`),
      infoRow('上榜原因', x.reason || '—', true),
      infoRow('买入 / 卖出 / 净额', `${moneyText(x.buy)} / ${moneyText(x.sell)} / ${moneyText(x.net)}`),
      infoRow('当日涨跌幅 / 换手', `${pctText(x.pct)} / ${x.turnover != null ? num(x.turnover) + '%' : '—'}`),
    ]),
    group('买入前五营业部', seatRows(x.buy_seats, 'buy')),
    group('卖出前五营业部', seatRows(x.sell_seats, 'sell')));
  sheet({ title: '龙虎榜', body, plain: true, submitLabel: '关闭', hideCancel: true });
}

/* 股票详情 */
DETAILS.stock = (view) => {
  const s = getStock(view.code);
  if (!s) return notFound('股票');
  const segV = view.seg || 'overview';
  const links = linksOfCode(s.code);
  const order = { 核心: 0, 相关: 1, 边缘: 2 };
  links.sort((a, b) => (order[a.strength] ?? 3) - (order[b.strength] ?? 3));
  const body = h('div');

  if (segV === 'overview') {
    /* 当日行情块（v6.2）：有快照就用快照，没有就退回主数据里的最新价；缺值显示「—」 */
    const q = marketQuote(s.code);
    const dvx = marketDividend(s.code);
    const dyShow = q && q.dy != null ? num(q.dy) + '%'
      : (dvx && dvx.y != null ? num(dvx.y) + '%*' : '—');
    if (q) {
      body.append(h('div', { class: 'kv-grid' },
        h('div', { class: 'kv' }, h('div', { class: 'k' }, '收盘'),
          h('div', { class: 'v' }, q.close != null ? num(q.close) : '—')),
        h('div', { class: 'kv' }, h('div', { class: 'k' }, '涨跌幅'),
          h('div', { class: 'v' }, pctEl(q.pct))),
        kv('换手率', q.turnover != null ? num(q.turnover) + '%' : '—'),
        kv('PE(TTM)', q.pe != null ? num(q.pe) : (s.pe_ttm != null ? num(s.pe_ttm) : '—'))));
      /* 行情（v9.3）：与基本面同一套两列网格，不再一行一个长条 */
      body.append(group(`行情 · ${q.date || ''}`, [
        h('div', { class: 'fact-grid three' },
          factCell('开盘', q.open != null ? num(q.open) : '—', true),
          factCell('最高', q.high != null ? num(q.high) : '—', true),
          factCell('最低', q.low != null ? num(q.low) : '—', true),
          factCell('成交量', q.volume != null ? num(q.volume, 0) + ' 手' : '—', true),
          factCell('成交额', moneyText(q.amount), true),
          factCell('总市值', yiText(q.tmv), true),
          factCell('流通市值', yiText(q.fmv), true),
          factCell('股息率', dyShow, true),
          factCell('PB', s.pb != null ? num(s.pb) : '—')),
      ]));
      if (dvx && dvx.y != null && (q.dy == null)) {
        body.append(h('div', { class: 'fact-note' },
          h('span', { class: 'k' }, '股息率*'),
          h('span', { class: 'v' }, `自算 TTM：过去 12 个月已实施现金分红 ${dvx.n || 0} 笔 ÷ 现价；仅展示，不参与评分`)));
      }
    } else {
      body.append(h('div', { class: 'kv-grid' },
        kv('最新价', s.price != null ? num(s.price) : '—'), kv('总市值', s.mcap != null ? num(s.mcap) : '—'),
        kv('PE(TTM)', s.pe_ttm != null ? num(s.pe_ttm) : '—'), kv('PB', s.pb != null ? num(s.pb) : '—')));
      if (s.price_date) body.append(h('div', { class: 'banner' }, h('span', { class: 'ico', html: I.clock }), h('span', null, `行情日期 ${fullDate(s.price_date)}`)));
    }
    const lhbs = lhbOfCode(s.code);
    if (lhbs.length) {
      body.append(group(`龙虎榜 · ${lhbs.length} 次`, lhbs.slice(0, 6).map((x) => row({
        title: `${esc(x.reason || '上榜')}`,
        sub: `买 ${moneyText(x.buy)} · 卖 ${moneyText(x.sell)} · 净 ${moneyText(x.net)}`,
        right: h('span', { class: 'row-meta' }, h('span', { class: 't3' }, x.date || ''), pctEl(x.pct)),
        onClick: () => lhbSheet(x),
      }))));
    }
    /* 基本面（v9.3 精简）：两列紧凑网格，名称与代码已在标题行，不再重复；简介最多三行 */
    body.append(group('基本面', [
      h('div', { class: 'fact-grid' },
        factCell('代码', s.code, true),
        factCell('市场', s.market),
        factCell('行业', s.industry),
        factCell('上市日期', s.listing_date),
        factCell('状态', statusLabel(s.status)),
        factCell('所属概念', `${conceptCountOfCode(s.code)} 个`),
        s.profile ? h('div', { class: 'fact-note' },
          h('span', { class: 'k' }, '简介'), h('span', { class: 'v clamp3' }, s.profile)) : null),
    ]));
    const core = links.filter((l) => l.strength === '核心');
    const loadedCids0 = new Set(links.map((l) => l.cid));
    const coreIdx = thsCidsOfCode(s.code)
      .filter((cid) => !loadedCids0.has(cid) && getConcept(cid) && (IX.thsByCid.get(cid).core || []).includes(s.code))
      .slice(0, 6)
      .map((cid) => thsConceptRow(s.code, cid));
    if (core.length || coreIdx.length) body.append(group(`核心概念 · ${core.length + coreIdx.length}`, [...core.map((l) => conceptRow(l)), ...coreIdx]));
    const tl = timelineOf({ code: s.code }).slice(0, 5);
    if (tl.length) body.append(group('最新动态', tl.map((x) => timelineRow(x)), { label: '全部', onClick: () => { view.seg = 'timeline'; render(); } }));
    const exS = excSection('entity', { code: s.code });
    if (exS) body.append(exS);
    const rel = (IX.relByCode.get(s.code) || []).slice(0, 6);
    if (rel.length) body.append(group('关联公司', rel.map((r) => relationRow(r, s.code))));
  } else if (segV === 'relations') {
    const loadedCids = new Set(links.map((l) => l.cid));
    const idxRows = thsCidsOfCode(s.code)
      .filter((cid) => !loadedCids.has(cid) && getConcept(cid))
      .map((cid) => thsConceptRow(s.code, cid));
    body.append(group(`概念 · ${links.length + idxRows.length}`, [...links.map((l) => conceptRow(l)), ...idxRows], { label: '添加', onClick: () => editLink({ code: s.code }) }));
    const biz = IX.bizByCode.get(s.code) || [];
    body.append(group(`业务 · ${biz.length}`, biz.map((b) => row({
      title: `${esc(b.name)} <span class="t3">${esc(b.kind || '')}</span>`,
      sub: b.detail ? esc(b.detail) : '',
      right: b.revenue_share != null ? h('span', { class: 't2 num' }, pct(b.revenue_share)) : null,
      onClick: () => editBusiness(b),
    })), { label: '添加', onClick: () => editBusiness({ code: s.code }) }));
    const inds = IX.indByCode.get(s.code) || [];
    if (inds.length) body.append(group('所属行业', inds.map((si) => row({
      title: esc((DB.industries.get(si.iid) || {}).name || si.iid),
      sub: `${si.role || ''}${si.note ? ' · ' + esc(si.note) : ''}`,
      right: si.revenue_share != null ? h('span', { class: 't2 num' }, pct(si.revenue_share)) : null,
    }))));
    const rel = IX.relByCode.get(s.code) || [];
    if (rel.length) body.append(group('公司关系', rel.map((r) => relationRow(r, s.code))));
    const chain = IX.chainByNode.get(`stock:${s.code}`) || [];
    if (chain.length) body.append(group('产业链', chain.map((c) => chainRow(c, s.code))));
  } else if (segV === 'data') {
    const fins = IX.finByCode.get(s.code) || [];
    const mets = IX.metByCode.get(s.code) || [];
    body.append(h('div', { class: 'btn-row' },
      h('button', { class: 'btn small', onClick: () => editFinancial({ code: s.code }) }, '添加财务'),
      h('button', { class: 'btn small', onClick: () => editMetric({ code: s.code }) }, '添加指标')));
    if (fins.length) {
      const byPeriod = new Map();
      fins.forEach((f) => { const k = f.period || '—'; if (!byPeriod.has(k)) byPeriod.set(k, []); byPeriod.get(k).push(f); });
      [...byPeriod.entries()].sort((a, b) => String(b[0]).localeCompare(String(a[0]))).forEach(([period, arr]) => {
        body.append(h('div', { class: 'table-wrap' },
          h('table', { class: 'data' },
            h('thead', null, h('tr', null, h('th', null, period), h('th', null, '数值'), h('th', null, '同比'))),
            h('tbody', null, arr.map((f) => h('tr', { class: 'tap', onClick: () => editFinancial(f) },
              h('td', null, h('span', { class: 'nm' }, f.item), h('span', { class: 'per' }, ` ${f.statement || ''}`)),
              h('td', { class: 'val' }, f.value != null ? `${num(f.value)}${f.unit ? ' ' + f.unit : ''}` : (f.value_text || '—')),
              h('td', { class: 'per num' }, f.yoy != null ? `${num(f.yoy)}%` : '—')))))));
      });
    }
    if (mets.length) {
      const byCat = new Map();
      mets.forEach((m) => { const k = m.category || '其他'; if (!byCat.has(k)) byCat.set(k, []); byCat.get(k).push(m); });
      [...byCat.entries()].forEach(([cat, arr]) => body.append(h('div', { class: 'table-wrap' },
        h('table', { class: 'data' },
          h('thead', null, h('tr', null, h('th', null, cat), h('th', null, '数值'), h('th', null, '日期'))),
          h('tbody', null, arr.map((m) => h('tr', { class: 'tap', onClick: () => editMetric(m) },
            h('td', null, h('span', { class: 'nm' }, m.name), m.period ? h('span', { class: 'per' }, ` ${m.period}`) : null),
            h('td', { class: 'val' }, m.value != null ? `${num(m.value)}${m.unit ? ' ' + m.unit : ''}` : (m.value_text || '—')),
            h('td', { class: 'per' }, shortDate(m.date) || '—'))))))));
    }
    if (!fins.length && !mets.length) body.append(emptyState('还没有数据', ''));
  } else if (segV === 'timeline') {
    const kinds = view.kinds || ['note', 'event', 'report'];
    body.append(h('div', { class: 'chips' }, [
      { value: 'all', label: '全部' }, { value: 'note', label: '资料' },
      { value: 'event', label: '事件' }, { value: 'report', label: '研报' },
    ].map((o) => h('button', { class: `chip ${(view.kindFilter || 'all') === o.value ? 'on' : ''}`, onClick: () => { view.kindFilter = o.value; render(); } }, o.label))));
    body.append(renderTimeline(timelineOf({ code: s.code, kinds: view.kindFilter && view.kindFilter !== 'all' ? [view.kindFilter] : undefined })));
  } else if (segV === 'views') {
    body.append(group('我的观点', [      h('div', { class: 'row' },
        h('div', { class: 'grow' },
          s.my_view
            ? h('div', { class: 'note-body', style: { fontSize: '15px' } }, s.my_view)
            : h('span', { class: 't2' }, '还没有写下你的观点')),
        h('button', { class: 'btn small', onClick: () => editStock(s) }, '编辑')),
    ]));
    const vs = IX.viewByCode.get(s.code) || [];
    body.append(group(`研究观点 · ${vs.length}`, vs.map(viewRow), { label: '添加', onClick: () => editView({ code: s.code }) }));
    /* 只有「主覆盖」的研报进默认机构观点；实质提及单列，顺带提及不在这里刷屏（审查报告 3.15） */
    const byRole = reportsOfCodeByRole(s.code);
    if (byRole.primary.length) {
      const byDate = byRole.primary.slice().sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
      const tps = byDate.map((r) => r.target_price).filter((v) => v != null).map(Number);
      const orgs = new Set(byDate.map((r) => r.org).filter(Boolean));
      const latest = byDate[0];
      const latestRating = latest && latest.rating ? latest.rating : '—';
      const tpRange = tps.length
        ? (Math.min(...tps) === Math.max(...tps) ? `${num(Math.min(...tps))} 元` : `${num(Math.min(...tps))}–${num(Math.max(...tps))} 元`)
        : '—';
      body.append(h('div', { class: 'kv-grid' },
        kv('最新评级', latestRating), kv('目标价区间', tpRange),
        kv('覆盖机构', orgs.size ? `${orgs.size} 家` : '—'), kv('研报篇数', byDate.length)));
      body.append(group(`机构观点 · ${byDate.length}`, byDate.map((r) => timelineRow({ kind: 'report', ...r }))));
    }
    if (byRole.material.length) {
      body.append(group(`相关提及 · ${byRole.material.length}`, byRole.material.map((r) => timelineRow({ kind: 'report', ...r }))));
    }
    const reps = byRole.primary;
    const ai = DB.ai.filter((a) => a.target_type === 'stock' && a.target_id === s.code);
    if (ai.length) body.append(group('AI 分析记录', ai.map((a) => row({
      title: esc(a.question || '分析结论'),
      sub: `${esc(a.conclusion || '')} · 置信度 ${Math.round((a.confidence || 0) * 100)}% · ${dateTime(a.created_at)}`,
    }))));
    if (!vs.length && !reps.length && !ai.length) body.append(emptyState('还没有观点', ''));
  } else if (segV === 'excerpts') {
    const ex = excSection('entity', { code: s.code });
    body.append(ex || emptyState('还没有资料原文摘录', ''));
  }

  return detailShell({
    title: s.name,
    right: { icon: 'edit', label: '编辑', onClick: () => editStock(s) },
    hero: h('div', { class: 'hero' },
      h('h2', null, s.name),
      h('div', { class: 'sub' }, h('span', { class: 'code' }, s.code), s.market ? h('span', { class: 'badge' }, s.market) : null,
        s.industry ? h('span', null, s.industry) : null, h('span', { class: `dot ${s.status || 'watch'}` }), h('span', null, statusLabel(s.status)), pendingBadge(s)),
      coreLineOf(s.code),
      s.profile ? h('p', { class: 'desc' }, s.profile) : null),
    segs: [
      { value: 'overview', label: '概览' }, { value: 'relations', label: '关联' },
      { value: 'data', label: '数据' }, { value: 'timeline', label: '时间线' }, { value: 'views', label: '观点' },
      { value: 'excerpts', label: '摘录' },
    ],
    segValue: segV, onSeg: (v) => { view.seg = v; render(); },
    body,
  });
};

function statusLabel(st) {
  return ({ hold: '持仓', watch: '关注', track: '跟踪', archived: '归档', none: '未分类' })[st] || '未分类';
}
function infoRow(k, v, multiline, mono) {
  return h('div', { class: `row kvrow ${multiline ? 'multi' : ''}` },
    h('span', { class: 'kvk' }, k),
    h('span', { class: `kvv ${mono ? 'mono' : ''}` }, v == null || v === '' ? '—' : String(v)));
}
function factCell(k, v, mono) {
  const val = (v == null || v === '') ? '—' : String(v);
  return h('div', { class: 'fact-cell' },
    h('span', { class: 'k' }, k),
    h('span', { class: `v${mono ? ' mono' : ''}` }, val));
}
/* 入选理由就地展开：展开状态存在模块级 Set 里，跨 render 重绘保留（key = 代码|概念id） */
const BasisOpen = new Set();
const basisKey = (code, cid) => `${code}|${cid}`;

/* 概念行（股票详情里）：点行进概念详情；点右侧「理由」就地展开入选理由，不跳转 */
function conceptRow(l) {
  const code = l.code;
  const cid = l.cid;
  const c = getConcept(cid);
  const key = basisKey(code, cid);
  const open = BasisOpen.has(key);
  const panel = h('div', { class: 'basis-panel', 'data-basis-panel': '1', style: { display: open ? '' : 'none' } });

  const fill = () => {
    panel.innerHTML = '';
    const src = getSource(l.source_id);
    panel.append(h('div', { class: 'bp-meta' },
      strengthBadge(l.strength),
      evBadge(l.evidence_level),
      l.confidence != null ? h('span', { class: 't3' }, confText(l.confidence)) : null,
      l.valid_from ? h('span', { class: 't3' }, `有效起 ${l.valid_from}`) : null));
    panel.append(h('div', { class: 'bp-text' }, l.basis || '该关联没有记录原文入选理由'));
    if (src) {
      const url = src.url_pattern ? src.url_pattern.replace('{code}', String(code).slice(0, 6)) : src.url;
      panel.append(h('div', { class: 'bp-src' },
        h('span', { class: 'bp-src-name' }, `来源：${src.publisher || src.title || '—'}`),
        src.locator ? h('span', { class: 'bp-locator' }, String(src.locator).replace('{code}', String(code).slice(0, 6))) : null));
      if (url) panel.append(h('div', { class: 'btn-row', style: { marginTop: '8px' } },
        h('button', { class: 'btn small', onClick: (e) => { e.stopPropagation(); openUrl(url); } }, '查看来源原文')));
    }
  };

  const btn = h('button', {
    class: `basis-toggle ${open ? 'on' : ''}`,
    'data-basis-toggle': '1',
    'aria-expanded': open ? 'true' : 'false',
    'aria-label': open ? '收起入选理由' : '展开入选理由',
    title: open ? '收起入选理由' : '展开入选理由',
  }, h('span', { class: 'bt-label' }, '理由'), h('span', { class: 'ico bt-chev', html: I.chev }));

  const head = h('div', { class: 'row tap concept-row', 'data-basis-row': key, 'data-code': code, 'data-cid': String(cid) },
    h('span', { class: 'grow' },
      h('span', { class: 't1 clamp2', html: `${esc(c ? c.name : cid)} <span class="t3">${esc(c ? (c.category || '') : '')}</span>` }),
      l.basis
        ? h('span', { class: 't2 clamp2 basis' }, l.basis)
        : h('span', { class: 't2' }, l.strength ? `${l.strength} · 暂无原文理由` : '暂无原文理由')),
    h('span', { class: 'row-right' }, strengthBadge(l.strength), evBadge(l.evidence_level), btn));

  const toggle = () => {
    const nowOpen = !BasisOpen.has(key);
    if (nowOpen) BasisOpen.add(key); else BasisOpen.delete(key);
    btn.classList.toggle('on', nowOpen);
    btn.setAttribute('aria-expanded', nowOpen ? 'true' : 'false');
    btn.title = nowOpen ? '收起入选理由' : '展开入选理由';
    panel.style.display = nowOpen ? '' : 'none';
    if (nowOpen) fill();
  };

  head.addEventListener('click', (e) => {
    const hit = e.target && e.target.closest ? e.target.closest('[data-basis-toggle]') : null;
    if (hit) { e.stopPropagation(); toggle(); return; }
    push({ type: 'concept', id: cid });
  });

  if (open) fill();
  return h('div', { class: 'concept-block' }, head, panel);
}

/* 分片未载入的概念行：同样可就地展开，展开时给出下载入口（理由在分片里） */
function thsConceptRow(code, cid) {
  const c = getConcept(cid);
  const e = IX.thsByCid.get(cid);
  const isCore = !!(e && (e.core || []).includes(code));
  const key = basisKey(code, cid);
  const open = BasisOpen.has(key);
  const sid = e && e.shard ? e.shard : null;
  const panel = h('div', { class: 'basis-panel', 'data-basis-panel': '1', style: { display: open ? '' : 'none' } });

  const fill = () => {
    panel.innerHTML = '';
    panel.append(h('div', { class: 'bp-meta' }, strengthBadge(isCore ? '核心' : '相关'),
      h('span', { class: 't3' }, isCore ? '同花顺标注龙头股' : '同花顺板块成分股')));
    const hint = h('div', { class: 'bp-text' }, sid
      ? '该板块内容还没随同步落地，重新同步一次即可补齐。'
      : '该板块没有配置分片，暂时拿不到入选理由。');
    panel.append(hint);
    if (sid) {
      const row0 = h('div', { class: 'btn-row' }, h('button', {
        class: 'btn small primary',
        onClick: (ev) => {
          ev.stopPropagation();
          hint.textContent = '正在下载该板块的入选理由…';
          ensureShard(cid).then((r) => {
            const bad = typeof r === 'string' && r.startsWith('error');
            if (bad) { hint.textContent = `下载失败：${Shards.failed.get(sid) || '网络错误'}，可稍后重试`; return; }
            if (r === 'nourl') { hint.textContent = '该板块分片地址缺失，请先同步最新数据'; return; }
            renderSafe();
          });
        },
      }, '下载入选理由'));
      panel.append(row0);
    }
  };

  const btn = h('button', {
    class: `basis-toggle ${open ? 'on' : ''}`,
    'data-basis-toggle': '1',
    'aria-expanded': open ? 'true' : 'false',
    'aria-label': open ? '收起入选理由' : '展开入选理由',
    title: open ? '收起入选理由' : '展开入选理由',
  }, h('span', { class: 'bt-label' }, '理由'), h('span', { class: 'ico bt-chev', html: I.chev }));

  const head = h('div', { class: 'row tap concept-row', 'data-basis-row': key, 'data-code': code, 'data-cid': String(cid) },
    h('span', { class: 'grow' },
      h('span', { class: 't1 clamp2', html: `${esc(c ? c.name : cid)} <span class="t3">同花顺板块</span>` }),
      h('span', { class: 't2' }, isCore ? '龙头股 · 入选理由待下载' : '成分股 · 入选理由待下载')),
    h('span', { class: 'row-right' }, strengthBadge(isCore ? '核心' : '相关'), btn));

  const toggle = () => {
    const nowOpen = !BasisOpen.has(key);
    if (nowOpen) BasisOpen.add(key); else BasisOpen.delete(key);
    btn.classList.toggle('on', nowOpen);
    btn.setAttribute('aria-expanded', nowOpen ? 'true' : 'false');
    btn.title = nowOpen ? '收起入选理由' : '展开入选理由';
    panel.style.display = nowOpen ? '' : 'none';
    if (nowOpen) fill();
  };

  head.addEventListener('click', (e) => {
    const hit = e.target && e.target.closest ? e.target.closest('[data-basis-toggle]') : null;
    if (hit) { e.stopPropagation(); toggle(); return; }
    push({ type: 'concept', id: cid });
  });

  if (open) fill();
  return h('div', { class: 'concept-block' }, head, panel);
}
/* 关联依据（入选理由全文 + 来源） */
function showLinkBasis(l) {
  const s = getStock(l.code);
  const c = getConcept(l.cid);
  const src = getSource(l.source_id);
  const body = h('div');
  body.append(h('div', { class: 'form-group' }, h('label', null, '入选理由（原文）'),
    h('div', { class: 'card' }, h('div', { class: 'row' },
      h('div', { class: 'grow note-body' }, l.basis || '该关联没有记录原文理由'))) ));
  body.append(h('div', { class: 'form-group' }, h('label', null, '关联信息'),
    h('div', { class: 'card' },
      infoRow('股票', `${s ? s.name : ''} ${l.code}`.trim(), false, true),
      infoRow('概念', c ? c.name : String(l.cid)),
      infoRow('关联强度', l.strength || '相关'),
      infoRow('证据等级', EV_LABEL[l.evidence_level] || '事实'),
      infoRow('可信度', confText(l.confidence)),
      infoRow('有效起', l.valid_from || '—'))));
  if (src) {
    const srcUrl = src.url_pattern ? src.url_pattern.replace('{code}', String(l.code).slice(0, 6)) : src.url;
    body.append(h('div', { class: 'form-group' }, h('label', null, '来源'),
      h('div', { class: 'card' },
        h('div', { class: 'row' }, h('div', { class: 'grow' },
          h('span', { class: 't1' }, src.publisher || '来源'),
          h('span', { class: 't2' }, src.title || ''))),
        src.locator ? h('div', { class: 'row' }, h('div', { class: 'grow' }, h('span', { class: 't2' }, src.locator.replace('{code}', String(l.code).slice(0, 6))))) : null,
        srcUrl ? h('div', { class: 'btn-row' }, h('button', { class: 'btn small', onClick: () => openUrl(srcUrl) }, '打开原文')) : null)));
  }
  sheet({ title: '关联依据', body, plain: true, submitLabel: '关闭', hideCancel: true });
}

function relationRow(r, self) {
  const other = r.code_a === self ? r.code_b : r.code_a;
  const os = getStock(other);
  return row({
    title: `${esc(os ? os.name : other)} <span class="code">${esc(other)}</span>`,
    sub: `${r.relation || ''}${r.detail ? ' · ' + esc(r.detail) : ''}`,
    right: h('span', { class: 'row-meta' }, evBadge(r.evidence_level), h('span', { class: 'chev', html: I.chev })),
    onClick: () => push({ type: 'stock', code: other }),
  });
}
function chainRow(c, self) {
  const isUp = c.dir === 'up';
  const otherType = isUp ? c.down_type : c.up_type;
  const otherId = isUp ? c.down_id : c.up_id;
  const label = otherType === 'stock' ? stockName(otherId) : ((DB.industries.get(Number(otherId)) || {}).name || otherId);
  return row({
    title: `${isUp ? '下游' : '上游'} · ${esc(label)}`,
    sub: `${c.relation || ''}${c.business_note ? ' · ' + esc(c.business_note) : ''}`,
    onClick: otherType === 'stock' ? () => push({ type: 'stock', code: otherId }) : null,
  });
}
function viewRow(v) {
  return h('div', { class: 'row viewrow' },
    h('span', { class: 'grow' },
      h('span', { class: 'meta-line' }, h('span', { class: 'badge accent' }, v.kind || '逻辑'),
        h('span', { class: `badge ${v.stance === '看多' ? 'core' : v.stance === '看空' ? 'edge' : 'rel'}` }, v.stance || '中性'),
        h('span', { class: 't3' }, `${v.author || '我'} · ${dateTime(v.created_at)}`)),
      v.title ? h('span', { class: 't1', style: { display: 'block', marginTop: '6px' } }, v.title) : null,
      h('span', { class: 'note-body', style: { fontSize: '15px', display: 'block', marginTop: '4px' } }, v.content)));
}
function renderTimeline(items) {
  if (!items.length) return emptyState('还没有记录', '');
  const byDate = new Map();
  items.forEach((x) => { const k = x.date || '未标日期'; if (!byDate.has(k)) byDate.set(k, []); byDate.get(k).push(x); });
  const wrap = h('div');
  [...byDate.entries()].forEach(([date, arr]) => wrap.append(group(fullDate(date), arr.map((x) => timelineRow(x)))));
  return wrap;
}

/* 资料 / 事件 / 研报 详情 */
/* ---------------- 时效条目展示（解禁 / 风险监控 / 严重异动） ---------------- */
const ALERT_KIND_ORDER = { 解禁: 0, 风险监控: 1, 严重异动: 2 };
const ALERT_LEVEL_TEXT = { 高: '高风险', 中: '关注', 低: '提示' };
/* 解禁倒计时看 event_date（事件日），不是 expire_at（资料失效日）——两者故意分开 */
function eventCountdown(ed) {
  if (!ed) return '';
  const t = Date.parse(String(ed) + 'T00:00:00');
  if (Number.isNaN(t)) return '';
  const d = Math.ceil((t - Date.now()) / 86400000);
  if (d < 0) return '已解禁';
  if (d === 0) return '今日解禁';
  return `还剩 ${d} 天`;
}
function alertRows(list) {
  return list.slice().sort((a, b) =>
    (ALERT_KIND_ORDER[a.kind] ?? 9) - (ALERT_KIND_ORDER[b.kind] ?? 9)
    || String(a.event_date || '').localeCompare(String(b.event_date || ''))
    || (b.level === '高' ? 1 : 0) - (a.level === '高' ? 1 : 0)
  ).map((a) => {
    const bits = [a.label, a.kind === '解禁' ? eventCountdown(a.event_date) : ''].filter(Boolean);
    const sub = bits.length ? bits.join(' · ') : String(a.detail || '').slice(0, 60);
    return row({
      title: `${esc(a.name)}${a.code ? ` <span class="code">${esc(a.code)}</span>` : ''}`,
      sub: esc(sub),
      right: h('span', { class: 'row-meta' }, h('span', { class: 'tag' }, ALERT_LEVEL_TEXT[a.level] || a.level)),
      onClick: a.code ? () => push({ type: 'stock', code: a.code }) : null,
    });
  });
}
function alertsGroup(list) {
  const ttl = ttlDays();
  return group(`时效条目 · ${list.length} 条（${ttl} 天后随资料移除）`, [
    ...alertRows(list),
    h('div', { class: 'hint', style: { padding: '6px 12px 2px' } }, `条目与原文在发布 ${ttlDays()} 天后一并移除。`),
  ]);
}

function recordDetail(kind, x) {
  if (!x) return notFound('记录');
  const src = getSource(x.source_id);
  const isNote = kind === 'note';
  const codes = isNote ? codesOfNote(x.id) : kind === 'event' ? codesOfEvent(x.id) : codesOfReport(x.id);
  const cids = isNote ? cidsOfNote(x.id) : kind === 'event' ? cidsOfEvent(x.id) : cidsOfReport(x.id);
  const tags = tagsOf(kind, x.id);
  const body = h('div');
  if (x.summary) body.append(h('div', { class: 'callout' }, h('span', { class: 'label' }, '摘要'), x.summary));
  if (x.content || x.desc) body.append(h('div', { class: 'group' }, h('div', { class: 'card' }, h('div', { class: 'row' }, h('div', { class: 'grow note-body' }, x.content || x.desc)))));
  if (isNote && expireTs(x)) {
    body.append(h('div', { class: 'callout' }, h('span', { class: 'label' }, '时效'),
      `本资料发布 ${ttlDays()} 天后自动移除（${dateTime(x.expire_at)}），原文本地不留存。`));
  }
  if (isNote) {
    const al = noteAlerts(x.id);
    if (al.length) body.append(alertsGroup(al));
  }
  /* 资料原文摘录：仅资料（notes）有；关系是「资料提及」，不是业务关联 */
  if (isNote) {
    const ex = excSection('note', x.id);
    if (ex) body.append(ex);
  }
  if (kind === 'event') {
    body.append(group('事件属性', [infoRow('类型', x.kind), infoRow('影响', x.impact), infoRow('日期', fullDate(x.date))]));
  }
  if (kind === 'report') {
    if ((x.status || 'active') === 'withdrawn') {
      body.append(h('div', { class: 'callout' }, h('span', { class: 'label' }, '已撤回'),
        '券商或来源方已撤回这篇报告，记录保留供追溯，不再出现在默认的机构观点列表里。'));
    }
    const analysts = Array.isArray(x.analysts) ? x.analysts.filter(Boolean).join(' / ')
      : String(x.analysts || '').trim();
    const k = reportKeyFacts(x);
    const ratingText = k.rating
      ? (k.ratingFrom && k.ratingFrom !== k.rating ? `${k.rating}（前次：${k.ratingFrom}）` : k.rating) : '—';
    const tpText = k.tp != null
      ? `${fixed(k.tp)}${k.currency === 'CNY' ? ' 元' : ' ' + k.currency}`
        + (k.tpPrev != null && k.tpPrev !== k.tp ? `（前次 ${fixed(k.tpPrev)}，${pctSigned(k.tpChg)}）` : '') : '—';

    /* 顺序固定（v6.3）：重点数据 → 核心观点 → 风险 → AI 摘要 → 原文链接与证据定位 → 其余元信息 */
    const keyRows = [infoRow('评级', ratingText), infoRow('目标价', tpText)];
    const fs = forecastsOfReport(x.id);
    const years = forecastYears(x.id);
    if (years.length) {
      const u0 = (forecastOf(x.id, years[0]) || {}).unit || '亿元';
      const cur0 = (forecastOf(x.id, years[0]) || {}).currency || k.currency;
      keyRows.push(h('div', { class: 'table-wrap' },
        h('table', { class: 'data' },
          h('thead', null,
            h('tr', null, h('th', null, '财年'), h('th', null, `营收（${u0}）`),
              h('th', null, `净利（${u0}）`), h('th', null, `EPS（${cur0 === 'CNY' ? '元' : cur0}）`), h('th', null, 'PE'))),
          h('tbody', null, years.map((y) => {
            const f = forecastOf(x.id, y) || {};
            const py = forecastOf(x.id, String(fyNum(y) - 1) + (String(y).includes('E') ? 'E' : ''));
            const g = (cur, prev) => (py ? growthRate(cur, prev) : null);
            const gp = g(f.net_profit, py && py.net_profit), ge = g(f.eps, py && py.eps);
            return h('tr', null,
              h('td', null, h('span', { class: 'nm' }, y)),
              h('td', { class: 'val' }, f.revenue != null ? `${num(f.revenue)}${gp != null ? ' ' + pctSigned(gp) : ''}` : '—'),
              h('td', { class: 'val' }, f.net_profit != null ? num(f.net_profit) : '—'),
              h('td', { class: 'val' }, f.eps != null ? fixed(f.eps, 3) + (ge != null ? ' ' + pctSigned(ge) : '') : '—'),
              h('td', { class: 'val' }, f.pe != null ? num(f.pe) : '—'));
          })))));
      const st = fs.map((f) => f.metric_status).filter(Boolean);
      if (st.includes('needs_review') || st.includes('partial')) {
        keyRows.push(h('div', { class: 'hint' }, '部分预测字段待核验，缺失项显示「—」，未做推算补全。'));
      }
    }
    body.append(group('重点数据', keyRows));

    const pts = Array.isArray(x.key_points) ? x.key_points.filter(Boolean) : [];
    if (pts.length) body.append(group('核心观点', pts.map((p) => h('div', { class: 'row' }, h('div', { class: 'grow note-body' }, `· ${p}`)))));
    const risks = Array.isArray(x.risks) ? x.risks.filter(Boolean) : [];
    if (risks.length) body.append(group('风险', risks.map((p) => h('div', { class: 'row' }, h('div', { class: 'grow note-body' }, `· ${p}`)))));
    const aiText = x.summary_ai || null;
    if (aiText || x.summary) {
      body.append(h('div', { class: 'callout' }, h('span', { class: 'label' }, aiText ? 'AI 摘要' : '摘要'),
        aiText || x.summary));
    }
    if (x.ai_inference) {
      body.append(h('div', { class: 'callout' }, h('span', { class: 'label' }, '推断（非原文）'), String(x.ai_inference)));
    }

    /* 原文链接与证据定位：把「哪一行数字来自原文哪一页」摊开，便于人工核对 */
    const locator = x.evidence || null;
    body.append(group('原文与证据', [
      x.url || (src && src.url) ? h('div', { class: 'row tap', onClick: () => openUrl(x.url || src.url) },
        h('span', { class: 'grow' }, h('span', { class: 't1', style: { color: 'var(--accent)' } }, '查看原文')), h('span', { class: 'chev', html: I.chev })) : null,
      infoRow('原文范围', ACCESS_LABEL[x.access_level] || '—'),
      infoRow('证据定位', locator ? evidenceText(locator) : '—', true),
      infoRow('内容指纹', x.content_hash ? String(x.content_hash).slice(0, 24) + '…' : '—', false, true),
      infoRow('解析状态', PARSE_LABEL[x.parse_status] || '—', false, false),
      infoRow('解析时间', x.parsed_at ? dateTime(x.parsed_at) : '—'),
    ].filter(Boolean)));

    body.append(group('研报信息', [
      infoRow('机构', x.org),
      infoRow('分析师', analysts || '—'),
      infoRow('报告类型', REPORT_TYPE_LABEL[x.report_type] || x.raw_report_type || x.report_type || '—'),
      infoRow('报告日期', fullDate(x.date)),
      infoRow('发布时间', x.published_at ? dateTime(x.published_at) : '—'),
      infoRow('采集时间', x.collected_at ? dateTime(x.collected_at) : '—'),
    ]));
    const rv = revisionsOfReport(x.id);
    if (rv.length) {
      body.append(group('评级 / 预测变化', rv.map((v) => row({
        title: `${esc(stockName(v.code) || v.code || '')} ${esc(METRIC_LABEL[v.metric] || v.metric || '')}${v.fiscal_year ? ' · ' + esc(v.fiscal_year) : ''}`,
        sub: `${esc(String(v.old_value == null ? '—' : v.old_value))} → ${esc(String(v.new_value == null ? '—' : v.new_value))} · ${dateTime(v.changed_at)}`,
      }))));
    }
  }
  if (codes.length && kind === 'report') {
    for (const role of ['primary', 'material', 'incidental']) {
      const links = (DB.report_stocks || []).filter((r) => String(r.rid) === String(x.id) && normRole(r.role) === role);
      if (!links.length) continue;
      body.append(group(role === 'primary' ? '主覆盖股票' : `相关股票 · ${ROLE_LABEL[role]}`, links.map((l) => {
        const s = getStock(l.code);
        const sub = l.evidence ? esc(String(l.evidence).slice(0, 60)) : (s ? esc(s.industry || '') : '');
        return row({ title: `${esc(s ? s.name : l.code)} <span class="code">${esc(l.code)}</span>`, sub, onClick: () => push({ type: 'stock', code: l.code }) });
      })));
    }
  } else if (codes.length) body.append(group('相关股票', codes.map((code) => {
    const s = getStock(code);
    return row({ title: `${esc(s ? s.name : code)} <span class="code">${esc(code)}</span>`, sub: s ? esc(s.industry || '') : '', onClick: () => push({ type: 'stock', code }) });
  })));
  if (cids.length) {
    /* 研报→概念是「证据化关联」（v9.5）：每条给出命中词、原文片段、位置、置信度与审核状态，
       低置信一律标「待确认」，不当作确定覆盖。 */
    const links = (kind === 'report' ? (DB.report_concepts || []).filter((r) => String(r.rid) === String(x.id)) : []);
    body.append(group(`相关概念 · ${cids.length}`, cids.map((cid) => {
      const c = getConcept(cid);
      if (!c) return null;
      const lk = links.find((r) => Number(r.cid) === Number(cid)) || {};
      const pend = lk.review_status && lk.review_status !== 'approved';
      const evd = lk.evidence ? `「${esc(String(lk.evidence).slice(0, 46))}」` : '';
      const meta = [lk.locator ? esc(lk.locator) : '', lk.confidence != null ? `置信 ${Math.round(Number(lk.confidence) * 100)}%` : '',
        lk.matched_term ? `命中「${esc(lk.matched_term)}」` : ''].filter(Boolean).join(' · ');
      return row({
        title: `${esc(c.name)}${pend ? ' <span class="badge">待确认</span>' : ''}`,
        sub: `${evd}${evd && meta ? ' · ' : ''}${meta || `${c.category || '概念'} · ${linksOfCid(cid).length} 只股票`}`,
        onClick: () => push({ type: 'concept', id: cid }),
      });
    }).filter(Boolean)));
  }
  if (tags.length) body.append(group('标签', [h('div', { class: 'row' }, h('div', { class: 'tagrow' }, tags.map((t) => h('span', { class: 'tag' }, t))))]));
  body.append(group('来源与证据', [
    infoRow('来源', src ? src.title : (x.source_name || '—'), true),
    infoRow('发布方', src ? src.publisher : '—'),
    infoRow('可信度', src ? `${src.credibility || 'B'} 级` : '—'),
    infoRow('发布时间', fullDate(src ? src.publish_date : x.date)),
    infoRow('引用位置', src ? src.locator : '—'),
    infoRow('证据等级', EV_LABEL[x.evidence_level] || '事实'),
    infoRow('置信度', confText(x.confidence)),
    infoRow('核实状态', x.review_status === 'approved' ? '已核实' : '待核实'),
    infoRow('入库时间', dateTime(x.created_at)),
    infoRow('更新时间', dateTime(x.updated_at)),
    x.url || (src && src.url) ? h('div', { class: 'row tap', onClick: () => openUrl(x.url || src.url) },
      h('span', { class: 'grow' }, h('span', { class: 't1', style: { color: 'var(--accent)' } }, '查看原文')), h('span', { class: 'chev', html: I.chev })) : null,
  ]));
  if (src && src.raw_excerpt) body.append(h('div', { class: 'callout' }, h('span', { class: 'label' }, '原文片段'), src.raw_excerpt));
  const verifyBtn = h('button', { class: 'btn small', onClick: async () => {
    const now = x.review_status === 'approved' ? 'pending' : 'approved';
    const r = await recordVerify(kind === 'note' ? 'notes' : kind === 'event' ? 'events' : 'reports', 'id', x.id, now === 'approved');
    if (!r.ok) return;                       /* 失败已在 pushOp 里提示，界面保持原状态 */
    toast(now === 'approved' ? '已标记为核实' : '已取消核实'); render();
  } }, x.review_status === 'approved' ? '取消核实' : '标记已核实');
  body.append(h('div', { class: 'btn-row' }, verifyBtn,
    h('button', { class: 'btn small', onClick: () => (kind === 'note' ? editNote(x) : kind === 'event' ? editEvent(x) : editReport(x)) }, '编辑'),
    h('button', { class: 'btn small danger', onClick: async () => {
      const r = await recordDelete(kind === 'note' ? 'notes' : kind === 'event' ? 'events' : 'reports', { id: x.id });
      if (!r.ok) return;
      toast('已删除（导出本地编辑后我会在库里同步删除）'); pop();
    } }, '删除')));
  const title = x.title || '（无标题）';
  return detailShell({
    title,
    hero: h('div', { class: 'hero' },
      h('h2', { style: { fontSize: '22px' } }, title),
      h('div', { class: 'sub' }, kindBadge(kind), isNote ? h('span', null, x.type || '') : null,
        x.date ? h('span', null, fullDate(x.date)) : null, pendingBadge(x))),
    body,
  });
}
DETAILS.note = (v) => recordDetail('note', getNote(v.id));

/* 时效提醒总览：解禁按事件日排（12/10 在前、12/14 在后），已过事件日但未到失效时间标「已解禁」 */
DETAILS.alerts = () => {
  const list = liveAlerts();
  const body = h('div');
  if (!list.length) {
    body.append(emptyState('没有在有效期内的条目', `时效资料（避雷针）发布 ${ttlDays()} 天后自动移除`));
  } else {
    for (const kind of ['解禁', '风险监控', '严重异动']) {
      const part = list.filter((a) => a.kind === kind);
      if (part.length) body.append(group(`${kind} · ${part.length} 条`, alertRows(part)));
    }
    body.append(h('div', { class: 'hint', style: { padding: '6px 16px 2px' } },
      `全部条目随资料在 ${dateTime((list[0] || {}).expire_at)} 一并移除。`));
  }
  return detailShell({ title: '时效提醒', body });
};
DETAILS.event = (v) => recordDetail('event', getEvent(v.id));
DETAILS.report = (v) => recordDetail('report', getReport(v.id));

/* 更新记录 */
DETAILS.changes = () => {
  const f = { kind: 'all' };
  const body = h('div');
  const paint = () => {
    body.innerHTML = '';
    const list = DB.changelog.filter((c) => f.kind === 'all' || c.action === f.kind);
    if (!list.length) { body.append(emptyState('没有变更记录', '')); return; }
    const byDate = new Map();
    list.forEach((c) => { const k = String(c.ts).slice(0, 10); if (!byDate.has(k)) byDate.set(k, []); byDate.get(k).push(c); });
    [...byDate.entries()].forEach(([d, arr]) => body.append(group(fullDate(d), arr.map((c) => row({
      title: `${esc(entityLabel(c.entity_type))} · ${actionLabel(c.action)}${c.field ? ' · ' + esc(c.field) : ''}`,
      sub: `${c.old_value ? '原：' + esc(String(c.old_value).slice(0, 60)) + ' → ' : ''}新：${esc(String(c.new_value || '').slice(0, 80))}`,
      right: h('span', { class: 't3' }, dateTime(c.ts).slice(11)),
    })))));
  };
  const wrap = h('div');
  wrap.append(h('div', { class: 'segbar' }, seg([
    { value: 'all', label: '全部' }, { value: 'create', label: '新增' }, { value: 'update', label: '修改' },
    { value: 'invalidate', label: '失效' }, { value: 'correct', label: '修正' },
  ], f.kind, (v) => { f.kind = v; paint(); })));
  wrap.append(body);
  paint();
  return detailShell({ title: '更新记录', body: wrap });
};
function entityLabel(t) {
  return ({ stock: '股票', concept: '概念', link: '关联', note: '资料', event: '事件', report: '研报',
    financial: '财务', metric: '指标', business: '业务', view: '观点', stock_relation: '公司关系' })[t] || t;
}
function actionLabel(a) {
  return ({ create: '新增', update: '修改', invalidate: '失效', correct: '修正', delete: '删除' })[a] || a;
}

/* 待核实与冲突 */
DETAILS.review = () => {
  const body = h('div');
  const pend = [];
  [...DB.notes.values()].forEach((x) => { if (x.review_status === 'pending') pend.push(['note', x]); });
  [...DB.events.values()].forEach((x) => { if (x.review_status === 'pending') pend.push(['event', x]); });
  [...DB.concepts.values()].forEach((x) => { if (x.review_status === 'pending') pend.push(['concept', x]); });
  body.append(group(`待核实 · ${pend.length}`, pend.slice(0, 60).map(([k, x]) => row({
    title: esc(x.title || x.name),
    sub: k === 'concept' ? '概念 · 点开可标记核实' : `${k === 'note' ? '资料' : '事件'} · ${fullDate(x.date)}`,
    onClick: () => push(k === 'concept' ? { type: 'concept', id: x.id } : { type: k, id: x.id }),
  }))));
  body.append(group(`数据冲突 · ${DB.conflicts.length}`, DB.conflicts.map((c) => row({
    title: `${esc(entityLabel(c.entity_type))} ${esc(c.entity_id)} · ${esc(c.field)}`,
    sub: `旧值：${esc(String(c.value_a || '').slice(0, 40))} / 新值：${esc(String(c.value_b || '').slice(0, 40))}`,
  }))));
  if (!pend.length && !DB.conflicts.length) body.append(emptyState('全部干净', ''));
  return detailShell({ title: '待核实与冲突', body });
};

/* 入库批次 */
DETAILS.batches = () => {
  const body = h('div');
  body.append(group(null, DB.batches.map((b) => row({
    title: `${fullDate(b.date)} · ${b.count || 0} 条`,
    sub: b.summary || '（无摘要）',
    right: h('span', { class: 't3' }, dateTime(b.created_at).slice(5)),
  }))));
  if (!DB.batches.length) body.append(emptyState('还没有批次', ''));
  return detailShell({ title: '入库批次', body });
};

function notFound(what) {
  return h('div', { class: 'pane-inner' }, navbar({ title: what, left: { icon: 'back', label: '返回', onClick: pop } }),
    h('div', { class: 'scroll' }, emptyState(`${what}不存在`, '数据可能已被同步替换')));
}

/* ------------------------------------------------------------ 表单 */
const MARKETS = ['SH', 'SZ', 'BJ', 'HK', 'US'];
const STATUS = [{ value: 'none', label: '未分类' }, { value: 'watch', label: '关注' }, { value: 'hold', label: '持仓' }, { value: 'track', label: '跟踪' }, { value: 'archived', label: '归档' }];
const CATS = ['概念', '题材', '行业', '产业链', '技术', '政策', '其他'];
const EVID = [{ value: 'fact', label: '事实（有一手依据）' }, { value: 'rumor', label: '传闻' }, { value: 'inference', label: 'AI 推断' }];
const STRENGTH = [{ value: '核心', label: '核心' }, { value: '相关', label: '相关' }, { value: '边缘', label: '边缘' }];

function editStock(s = {}) {
  formSheet({
    title: s.code ? '编辑股票' : '新增股票',
    values: s,
    fields: [
      { key: 'code', label: '代码', short: '代码', placeholder: '600519.SH', hint: 'A股可只填 6 位数字，会自动补市场后缀' },
      { key: 'name', label: '名称', short: '名称' },
      { key: 'market', label: '市场', short: '市场', type: 'select', options: MARKETS.map((m) => ({ value: m, label: m })) },
      { key: 'industry', label: '行业', short: '行业' },
      { key: 'listing_date', label: '上市日期', short: '上市', type: 'date' },
      { key: 'status', label: '状态', type: 'seg', options: STATUS },
      { key: 'profile', label: '基本面简介', type: 'textarea', rows: 3 },
      { key: 'my_view', label: '我的观点', type: 'textarea', rows: 4 },
      { key: 'price', label: '最新价', short: '最新价', type: 'number', unit: '元' },
      { key: 'mcap', label: '总市值', short: '市值', type: 'number', unit: '亿元' },
      { key: 'pe_ttm', label: 'PE(TTM)', short: 'PE', type: 'number' },
      { key: 'pb', label: 'PB', short: 'PB', type: 'number' },
    ],
    onSubmit: async (v) => {
      if (!v.code || !v.name) { toast('代码和名称必填', true); return false; }
      const code = normCode(v.code, v.market);
      const saved = await record('stocks', { ...v, code, evidence_level: v.evidence_level || 'fact' });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}
function normCode(code, market) {
  let c = String(code || '').trim().toUpperCase();
  if (c.includes('.')) return c;
  if (/^\d{6}$/.test(c)) {
    if (/^(60|68|51|58|90)/.test(c)) return c + '.SH';
    if (/^(00|30|15|16|18|20)/.test(c)) return c + '.SZ';
    if (/^(43|83|87|92)/.test(c)) return c + '.BJ';
  }
  return market ? `${c}.${market}` : c;
}

function editConcept(c = {}) {
  formSheet({
    title: c.id ? '编辑概念' : '新增概念',
    values: c,
    fields: [
      { key: 'name', label: '概念名称', short: '名称' },
      { key: 'category', label: '分类', type: 'seg', options: CATS.map((x) => ({ value: x, label: x })) },
      { key: 'alias', label: '别名', short: '别名', placeholder: '逗号分隔' },
      { key: 'keywords', label: '关键词', short: '关键词', placeholder: '用于检索，逗号分隔' },
      { key: 'definition', label: '定义', type: 'textarea', rows: 3 },
      { key: 'chain_note', label: '产业链位置', type: 'textarea', rows: 2 },
      { key: 'heat', label: '热度 0-100', short: '热度', type: 'number' },
      { key: 'evidence_level', label: '证据等级', type: 'seg', options: EVID },
    ],
    onSubmit: async (v) => {
      if (!v.name) { toast('名称必填', true); return false; }
      const saved = await record('concepts', { ...v, id: c.id, confidence: v.confidence ?? 0.8 });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editLink(l = {}) {
  const isStock = !!l.code;
  formSheet({
    title: '关联股票与概念',
    values: { strength: '相关', evidence_level: 'inference', ...l },
    fields: [
      isStock
        ? { key: 'concept', label: '概念', short: '概念', placeholder: '输入概念名称' }
        : { key: 'code', label: '股票', short: '股票', placeholder: '代码或名称' },
      { key: 'strength', label: '关联强度', type: 'seg', options: STRENGTH },
      { key: 'basis', label: '关联依据', type: 'textarea', rows: 3, placeholder: '为什么这只股票属于这个概念？写清依据，便于日后追溯' },
      { key: 'evidence_level', label: '证据等级', type: 'seg', options: EVID },
      { key: 'confidence', label: '可信度 0-1', short: '可信度', type: 'number', step: '0.05', hint: '事实 0.8-0.95，传闻 0.5-0.7，推断 0.3-0.6' },
    ],
    onSubmit: async (v) => {
      if (!v.code || !v.concept) { toast('股票和概念都要填', true); return false; }
      const code = normCode(v.code);
      if (!DB.stocks.has(code)) await record('stocks', { code, name: code, evidence_level: 'inference', confidence: 0.5 });
      const saved = await record('links', { code, concept: v.concept, strength: v.strength, basis: v.basis, evidence_level: v.evidence_level, confidence: v.confidence ?? 0.6 });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editNote(n = {}) {
  const values = { date: todayStr(), type: '新闻', importance: 3, ...n,
    stocks: n.id ? codesOfNote(n.id) : (n.stocks || []),
    concept_ids: n.id ? cidsOfNote(n.id) : (n.concept_ids || []) };
  formSheet({
    title: n.id ? '编辑资料' : '新增资料',
    values,
    fields: [
      { key: 'title', label: '标题', short: '标题' },
      { key: 'date', label: '日期', short: '日期', type: 'date' },
      { key: 'type', label: '类型', type: 'seg', options: ['新闻', '公告', '研报', '调研', '政策', '数据', '观点', '其他'].map((x) => ({ value: x, label: x })) },
      { key: 'summary', label: '摘要', type: 'textarea', rows: 2 },
      { key: 'content', label: '正文', type: 'textarea', rows: 6 },
      { key: 'source_name', label: '来源', short: '来源', placeholder: '如：财联社 / 公司公告' },
      { key: 'url', label: '原文链接', short: '链接' },
      { key: 'importance', label: '重要度 1-5', short: '重要度', type: 'number' },
      { key: 'stocks', label: '相关股票', type: 'multi', options: stockOptions },
      { key: 'concept_ids', label: '相关概念', type: 'multi', options: conceptOptions },
      { key: 'evidence_level', label: '证据等级', type: 'seg', options: EVID },
    ],
    danger: n.id ? () => { recordDelete('notes', { id: n.id }); pop(); } : null,
    onSubmit: async (v) => {
      if (!v.title) { toast('标题必填', true); return false; }
      const saved = await record('notes', { ...v, id: n.id || uid('n'), review_status: 'pending' });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editEvent(e = {}) {
  const values = { date: todayStr(), kind: '其他', impact: '中性', ...e,
    stocks: e.id ? codesOfEvent(e.id) : (e.stocks || []),
    concept_ids: e.id ? cidsOfEvent(e.id) : (e.concept_ids || []) };
  formSheet({
    title: e.id ? '编辑事件' : '新增事件',
    values,
    fields: [
      { key: 'title', label: '事件', short: '事件' },
      { key: 'date', label: '日期', short: '日期', type: 'date' },
      { key: 'kind', label: '类型', type: 'seg', options: ['业绩', '政策', '订单', '产能', '重组', '产品', '技术', '事故', '人事', '其他'].map((x) => ({ value: x, label: x })) },
      { key: 'impact', label: '影响', type: 'seg', options: [{ value: '利好', label: '利好' }, { value: '利空', label: '利空' }, { value: '中性', label: '中性' }] },
      { key: 'desc', label: '说明', type: 'textarea', rows: 4 },
      { key: 'stocks', label: '相关股票', type: 'multi', options: stockOptions },
      { key: 'concept_ids', label: '相关概念', type: 'multi', options: conceptOptions },
      { key: 'evidence_level', label: '证据等级', type: 'seg', options: EVID },
    ],
    danger: e.id ? () => { recordDelete('events', { id: e.id }); pop(); } : null,
    onSubmit: async (v) => {
      if (!v.title) { toast('事件必填', true); return false; }
      const saved = await record('events', { ...v, id: e.id || uid('e'), review_status: 'pending' });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editReport(r = {}) {
  const listToText = (v) => (Array.isArray(v) ? v.join('\n') : String(v || ''));
  const values = {
    date: todayStr(), ...r,
    analysts: Array.isArray(r.analysts) ? r.analysts.join('、') : (r.analysts || ''),
    key_points: listToText(r.key_points),
    risks: listToText(r.risks),
    stocks: r.id ? codesOfReport(r.id) : (r.stocks || []),
    concept_ids: r.id ? cidsOfReport(r.id) : (r.concept_ids || []),
  };
  const splitMultiline = (v) => String(v || '').split(/\n+/).map((x) => x.trim()).filter(Boolean);
  formSheet({
    title: r.id ? '编辑研报' : '新增研报',
    values,
    fields: [
      { key: 'title', label: '标题', short: '标题' },
      { key: 'org', label: '机构', short: '机构' },
      { key: 'analysts', label: '分析师', short: '分析师', placeholder: '多位用、分隔' },
      { key: 'date', label: '报告日期', short: '日期', type: 'date' },
      { key: 'report_type', label: '报告类型', type: 'seg', short: '类型',
        options: [...REPORT_TYPES].map((t) => ({ value: t, label: REPORT_TYPE_LABEL[t] })) },
      { key: 'rating', label: '评级', short: '评级', placeholder: '买入 / 增持 / 中性 / 减持' },
      { key: 'rating_from', label: '上次评级', short: '前评级', placeholder: '有评级变化时填' },
      { key: 'target_price', label: '目标价', short: '目标价', type: 'number', unit: '元' },
      { key: 'target_price_from', label: '上次目标价', short: '前目标价', type: 'number', unit: '元' },
      { key: 'summary', label: '核心观点', type: 'textarea', rows: 4 },
      { key: 'key_points', label: '核心逻辑（一行一条）', type: 'textarea', rows: 4 },
      { key: 'risks', label: '风险（一行一条）', type: 'textarea', rows: 3 },
      { key: 'url', label: '原文链接', short: '链接', placeholder: 'https://…' },
      { key: 'stocks', label: '主覆盖股票', type: 'multi', options: stockOptions,
        hint: '这里加的是「主覆盖」，会进个股页的机构观点；实质提及的研报由采集侧标注' },
      { key: 'concept_ids', label: '相关概念', type: 'multi', options: conceptOptions },
    ],
    danger: r.id ? async () => {
      const res = await recordDelete('reports', { id: r.id });
      if (res.ok) pop();
    } : null,
    onSubmit: async (v) => {
      if (!v.title) { toast('标题必填', true); return false; }
      let url = null;
      try { url = safeUrl(v.url); } catch (e) { toast(e.message, true); return false; }
      const payload = {
        ...v,
        url,
        id: r.id || uid('rep'),
        date: v.date || todayStr(),
        analysts: String(v.analysts || '').split(/[、,，/]+/).map((x) => x.trim()).filter(Boolean),
        key_points: splitMultiline(v.key_points),
        risks: splitMultiline(v.risks),
        status: r.status || 'active',
        review_status: r.review_status || 'pending',
        collected_at: r.collected_at || nowStr(),
        parse_status: r.parse_status || 'parsed',
        source_type: r.source_type || 'manual',
      };
      const saved = await record('reports', payload);
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function addMaterial() {
  const body = h('div', { class: 'form-card' },
    row({ title: '资料 / 新闻 / 公告', sub: '带来源与相关股票', lead: 'doc', onClick: () => { close(); editNote(); } }),
    row({ title: '事件', sub: '订单、业绩、政策、产能等', lead: 'flag', onClick: () => { close(); editEvent(); } }),
    row({ title: '机构研报', sub: '评级、目标价、核心观点', lead: 'stocks', onClick: () => { close(); editReport(); } }),
    row({ title: '研究观点', sub: '我的逻辑、判断、风险、催化', lead: 'edit', onClick: () => { close(); editView({}); } }));
  const { close } = sheet({ title: '新增', body });
}

function editView(v = {}) {
  formSheet({
    title: '研究观点',
    values: { kind: '逻辑', stance: '中性', author: '我', ...v },
    fields: [
      { key: 'kind', label: '类型', type: 'seg', options: ['逻辑', '判断', '风险', '催化', '结论'].map((x) => ({ value: x, label: x })) },
      { key: 'stance', label: '立场', type: 'seg', options: [{ value: '看多', label: '看多' }, { value: '看空', label: '看空' }, { value: '中性', label: '中性' }] },
      { key: 'code', label: '股票（可选）', short: '股票', placeholder: '代码或名称' },
      { key: 'concept', label: '概念（可选）', short: '概念' },
      { key: 'title', label: '标题', short: '标题' },
      { key: 'content', label: '内容', type: 'textarea', rows: 5 },
      { key: 'author', label: '作者', short: '作者', placeholder: '我 / AI / 机构' },
    ],
    onSubmit: async (v2) => {
      if (!v2.content) { toast('内容必填', true); return false; }
      const saved = await record('views', { ...v2, code: v2.code ? normCode(v2.code) : null, id: uid('v') });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editMetric(m = {}) {
  formSheet({
    title: m.id ? '编辑指标' : '新增指标',
    values: { category: '财务', date: todayStr(), ...m },
    fields: [
      { key: 'code', label: '股票', short: '股票', placeholder: '代码' },
      { key: 'category', label: '分类', type: 'seg', options: ['财务', '估值', '经营', '订单', '产能', '股东', '其他'].map((x) => ({ value: x, label: x })) },
      { key: 'name', label: '指标', short: '指标' },
      { key: 'value', label: '数值', short: '数值', type: 'number' },
      { key: 'value_text', label: '文本值', short: '文本', placeholder: '非数值时填写' },
      { key: 'unit', label: '单位', short: '单位', placeholder: '亿元 / % / 吨' },
      { key: 'period', label: '期间', short: '期间', placeholder: '2026Q3' },
      { key: 'date', label: '日期', short: '日期', type: 'date' },
    ],
    danger: m.id ? () => { recordDelete('metrics', { id: m.id }); render(); } : null,
    onSubmit: async (v) => {
      if (!v.name) { toast('指标名必填', true); return false; }
      const saved = await record('metrics', { ...v, code: normCode(v.code || m.code), id: m.id });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editFinancial(f = {}) {
  formSheet({
    title: f.id ? '编辑财务数据' : '新增财务数据',
    values: { statement: '主要指标', ...f },
    fields: [
      { key: 'code', label: '股票', short: '股票' },
      { key: 'statement', label: '报表', type: 'seg', options: ['主要指标', '利润表', '资产负债表', '现金流量表'].map((x) => ({ value: x, label: x })) },
      { key: 'item', label: '科目', short: '科目', placeholder: '营业收入 / 归母净利润 / 经营现金流' },
      { key: 'period', label: '报告期', short: '报告期', placeholder: '2026Q3' },
      { key: 'period_end', label: '期末日期', short: '期末', type: 'date' },
      { key: 'disclose_date', label: '披露日期', short: '披露', type: 'date' },
      { key: 'value', label: '数值', short: '数值', type: 'number' },
      { key: 'unit', label: '单位', short: '单位', placeholder: '亿元 / %' },
      { key: 'yoy', label: '同比', short: '同比', type: 'number', unit: '%' },
    ],
    danger: f.id ? () => { recordDelete('financials', { id: f.id }); render(); } : null,
    onSubmit: async (v) => {
      if (!v.item || !v.period) { toast('科目和报告期必填', true); return false; }
      const saved = await record('financials', { ...v, code: normCode(v.code || f.code), id: f.id });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

function editBusiness(b = {}) {
  formSheet({
    title: b.id ? '编辑业务' : '新增业务',
    values: { kind: '主营', ...b },
    fields: [
      { key: 'code', label: '股票', short: '股票' },
      { key: 'kind', label: '类型', type: 'seg', options: ['主营', '产品', '客户', '供应商', '技术', '产能', '渠道', '子公司'].map((x) => ({ value: x, label: x })) },
      { key: 'name', label: '名称', short: '名称' },
      { key: 'detail', label: '说明', type: 'textarea', rows: 3 },
      { key: 'revenue_share', label: '收入占比 0-1', short: '占比', type: 'number', step: '0.01' },
      { key: 'share_period', label: '占比期间', short: '期间', placeholder: '2026H1' },
    ],
    danger: b.id ? () => { recordDelete('business', { id: b.id }); render(); } : null,
    onSubmit: async (v) => {
      if (!v.name) { toast('名称必填', true); return false; }
      const saved = await record('business', { ...v, code: normCode(v.code || b.code), id: b.id });
      if (!saved.ok) return false;
      toast('已保存到本地编辑'); render();
    },
  });
}

/* ------------------------------------------------------------ 同步 / 导入导出 */
/* ------------------------------------------------------------ 同步事务（v6.2 staging）
   审查报告 3.3 / 4.1：先写暂存区、校验通过后才切 active 指针，坏包不动现有数据。
   同步链路（kernel + docs + 47 分片）与手动文件导入共用这一套：
     ① 解析 + 结构校验（validateKernel / validateDocs）
     ② 暂存 stg:kernel / stg:docs
     ③ 内存应用（失败整体回滚，磁盘没动）
     ④ 提交：d7 → k7 → active 指针（最后一步才是「生效」），清暂存
   同 hash 且 docs 完整 → 一个字节都不写（skipped）。 */
const V8 = { STG_K: 'stg:kernel', STG_D: 'stg:docs', ACTIVE: 'active' };

/* v9.14（复核第 2 项）：主数据包必须自带 sha256 清单，否则拒绝解析与落盘 */
function kernelHashReady(snap) {
  const m = (snap && snap.meta) || {};
  if (m.hashes !== 'sha256') throw new Error('主数据包缺少 sha256 校验口径（hashes），拒绝写入');
  if (!/^[0-9a-f]{64}$/.test(String(m.docs_sha256 || '').toLowerCase())) {
    throw new Error('主数据包缺少 docs_sha256 校验值，拒绝写入');
  }
  const shards = snap.shards || {};
  for (const sid of Object.keys(shards)) {
    const h = String((shards[sid] || {}).sha256 || '').toLowerCase();
    if (!/^[0-9a-f]{64}$/.test(h)) throw new Error(`分片 ${sid} 缺少 sha256 校验值，拒绝写入`);
  }
  return true;
}

function validateKernel(snap) {
  if (!snap || typeof snap !== 'object' || Array.isArray(snap)) throw new Error('数据格式不对：不是 JSON 对象');
  const isKernel = snap.kind === 'kernel' || snap.format === 'v7';
  if (!snap.stocks && !isKernel) throw new Error('数据格式不对：缺少 stocks 字段');
  if (!snap.meta || !snap.meta.hash) throw new Error('数据包没有版本 hash，拒绝提交');
  const schema = Number(snap.meta.schema || 0);
  if (schema > 9) throw new Error(`数据包 schema v${schema} 高于 App 支持的 v9，请先升级 App`);
  if (snap.shards != null && (typeof snap.shards !== 'object' || Array.isArray(snap.shards))) {
    throw new Error('分片清单格式不对');
  }
  const c = snap.meta.counts || {};
  const rows = snap.stocks && Array.isArray(snap.stocks.rows) ? snap.stocks.rows.length
    : Array.isArray(snap.stocks) ? snap.stocks.length : null;
  if (c.stocks && rows != null && rows !== c.stocks) {
    throw new Error(`股票数量与包内声明不一致（${rows} ≠ ${c.stocks}）`);
  }
  if (c.shards && snap.shards && Object.keys(snap.shards).length !== c.shards) {
    throw new Error(`分片数量与包内声明不一致（${Object.keys(snap.shards).length} ≠ ${c.shards}）`);
  }
  return snap;
}

function validateDocs(docs, kernel, text) {
  if (!docs || typeof docs !== 'object' || Array.isArray(docs)) throw new Error('资料正文包不是 JSON 对象');
  if (docs.kind && docs.kind !== 'docs') throw new Error('资料正文包类型不对：' + docs.kind);
  if (!Array.isArray(docs.notes) && !Array.isArray(docs.reports)) throw new Error('资料正文包缺少 notes / reports');
  if (docs.notes && !Array.isArray(docs.notes)) throw new Error('资料正文包 notes 不是数组');
  if (docs.reports && !Array.isArray(docs.reports)) throw new Error('资料正文包 reports 不是数组');
  const want = kernel && kernel.meta && kernel.meta.docs_size;
  if (want && text != null && text.length !== want) {
    throw new Error(`资料正文包不完整（收到 ${text.length} / 应为 ${want} 字符）`);
  }
  return docs;
}

/* docs 与 kernel 是否同一版本：计数对不上说明其中一个是旧的（例如上次只有正文包写成功） */
function docsMatchesKernel(docs, meta) {
  if (!docs) return false;
  const c = (meta && meta.counts) || {};
  const m = docs.meta || {};
  const pairs = [['notes', c.notes, m.notes], ['reports', c.reports, m.reports], ['excerpts', c.excerpts, m.excerpts]];
  for (const [, a, b] of pairs) {
    if (typeof a === 'number' && typeof b === 'number' && a !== b) return false;
  }
  return true;
}

async function stageWrite(key, obj) {
  const ok = await saveJsonGz(key, obj);
  if (ok !== true) throw new Error('暂存写入失败（本机存储空间可能不足）');
}
async function stageClear() {
  for (const k of [V8.STG_K, V8.STG_D]) { try { await Store.del(k); } catch (e) { /* ignore */ } }
}

/* ---- 版本化落盘（复核第 1 项）：
   每个 release 写到自己的 bundle:<rid>:kernel / bundle:<rid>:docs，写后回读核对；
   通过后在同一 IndexedDB 事务里更新 bundle:previous 与 bundle:active（指针最后切），
   任何一步失败都不改 active，旧版本继续可用。 */
async function writeBundleFiles(kernel, docs) {
  const rid = String((kernel.meta && kernel.meta.hash) || '');
  if (!rid) throw new Error('主数据包缺少 hash');
  const okK = await saveJsonGz(kernelKeyFor(rid), kernel);
  if (okK !== true) throw new Error('主数据包写入失败（本机存储空间可能不足）');
  const bk = await loadJsonGz(kernelKeyFor(rid));
  if (!bk || !bk.meta || String(bk.meta.hash || '') !== rid) {
    try { await Store.del(kernelKeyFor(rid)); } catch (e) { /* ignore */ }
    throw new Error('主数据包回读校验失败');
  }
  if (docs) {
    const okD = await saveJsonGz(docsKeyFor(rid), docs);
    if (okD !== true) {
      try { await Store.del(kernelKeyFor(rid)); } catch (e) { /* ignore */ }
      throw new Error('资料正文包写入失败（本机存储空间可能不足）');
    }
    const bd = await loadJsonGz(docsKeyFor(rid));
    if (!bd || !docsMatchesKernel(bd, kernel.meta)) {
      try { await Store.del(kernelKeyFor(rid)); await Store.del(docsKeyFor(rid)); } catch (e) { /* ignore */ }
      throw new Error('资料正文包回读校验失败');
    }
  } else {
    try { await Store.del(docsKeyFor(rid)); } catch (e) { /* ignore */ }
  }
  return rid;
}

async function activateBundle(rid, kernel, docs) {
  const prev = await Store.get(BUNDLE_ACTIVE);
  const marker = {
    rid, hash: rid,
    docs_size: docs ? ((kernel.meta && kernel.meta.docs_size) || 0) : 0,
    at: nowStr(),
  };
  const pairs = [];
  if (prev && prev.rid && String(prev.rid) !== String(rid)) {
    pairs.push([BUNDLE_PREV, { rid: String(prev.rid), hash: String(prev.rid), docs_size: prev.docs_size || 0, at: prev.at || '' }]);
  }
  pairs.push([BUNDLE_ACTIVE, marker]);
  const ok = await Store.setMany(pairs);
  if (ok !== true) throw new Error('版本指针写入失败（本机存储空间可能不足）');
  ACTIVE_RID = rid;
  return marker;
}

/** 提交点：先写新 release 命名空间并回读，再原子切换 previous/active 指针 */
async function commitStaged(kernel, docs) {
  const rid = await writeBundleFiles(kernel, docs);
  const marker = await activateBundle(rid, kernel, docs);
  await stageClear();
  return marker;
}

/** 读取某个 release 的 kernel：必须存在且 meta.hash 与 release_id 一致 */
async function readBundleKernel(rid) {
  if (!rid) return null;
  try {
    const k = await loadJsonGz(kernelKeyFor(rid));
    if (!k || !k.meta || String(k.meta.hash || '') !== String(rid)) return null;
    return k;
  } catch (e) { return null; }
}

/** 启动/回滚入口：只信 bundle:active；损坏则退回 bundle:previous 并把指针切回去；
    都没有时把旧版 k7/d7 迁移进 bundle:<hash>:*（复核第 1 项）。 */
async function loadActiveKernel() {
  const mark = await Store.get(BUNDLE_ACTIVE);
  const rid = mark && (mark.rid || mark.hash) ? String(mark.rid || mark.hash) : '';
  let kernel = await readBundleKernel(rid);
  if (kernel) { ACTIVE_RID = rid; return { kernel, rid, migrated: false, rolledBack: false }; }
  if (rid) {
    const prev = await Store.get(BUNDLE_PREV);
    const prid = prev && (prev.rid || prev.hash) ? String(prev.rid || prev.hash) : '';
    const pk = await readBundleKernel(prid);
    if (pk) {
      ACTIVE_RID = prid;
      await Store.setMany([[BUNDLE_ACTIVE, {
        rid: prid, hash: prid, docs_size: (prev && prev.docs_size) || 0,
        at: nowStr(), rolled_back_from: rid,
      }]]);
      return { kernel: pk, rid: prid, migrated: false, rolledBack: true };
    }
  }
  const old = await loadJsonGz(V7.K);
  if (old && old.meta && old.meta.hash) {
    const orid = String(old.meta.hash);
    const okK = await saveJsonGz(kernelKeyFor(orid), old);
    if (okK === true) {
      const oldDocs = await loadJsonGz(V7.D);
      if (oldDocs) await saveJsonGz(docsKeyFor(orid), oldDocs);
      const at = nowStr();
      await Store.setMany([[BUNDLE_ACTIVE, { rid: orid, hash: orid, docs_size: (old.meta && old.meta.docs_size) || 0, at }]]);
      ACTIVE_RID = orid;
      return { kernel: old, rid: orid, migrated: true, rolledBack: false };
    }
  }
  ACTIVE_RID = '';
  return { kernel: null, rid: '', migrated: false, rolledBack: false };
}

/** 清理除 active / previous 以外的旧 release 键，以及升版前的旧 k7/d7 键 */
async function cleanupOldBundles() {
  const active = activeRid();
  let prevRid = '';
  try {
    const prev = await Store.get(BUNDLE_PREV);
    if (prev && prev.rid) prevRid = String(prev.rid);
  } catch (e) { /* ignore */ }
  try {
    const keys = await Store.keys(BUNDLE_PRE);
    for (const k of keys) {
      if (k === BUNDLE_ACTIVE || k === BUNDLE_PREV) continue;
      const m = /^bundle:([^:]+):(kernel|docs)$/.exec(k);
      if (!m) continue;
      if (m[1] === active || m[1] === prevRid) continue;
      try { await Store.del(k); } catch (e) { /* ignore */ }
    }
  } catch (e) { /* ignore */ }
  if (active) {
    try { await Store.del(V7.K); await Store.del(V7.D); } catch (e) { /* ignore */ }
  }
}

/** 磁盘 → 内存：提交失败时把界面状态拉回上一版，不让用户看到「半新半旧」 */
async function reloadFromDisk() {
  const got = await loadActiveKernel();
  setData(got.kernel || (await Store.get('snapshot')) || emptySnap());
  if (typeof Shards !== 'undefined') { Shards.loaded.clear(); Shards.status.clear(); Shards.failed.clear(); Shards.loading.clear(); }
  const docs = activeRid() ? await loadJsonGz(docsKeyFor(activeRid())) : null;
  if (docs && docsMatchesKernel(docs, DB.meta)) mergeDocs(docs); else { Docs.loaded = false; replayLocalOps(); }
}

/** v9.3：同步内把 47 片概念内容一次全部下载并落盘（不再「点开概念才下载」）。
    4 路并发；每片先核对 sha256 再合并，落盘失败也计为失败，结果如实回传（复核第 2、10 项）。 */
async function syncAllShards(snap) {
  const sids = Object.keys((snap && snap.shards) || {});
  if (!sids.length) return { total: 0, ok: 0, failed: 0 };
  const rid = String((snap && snap.meta && snap.meta.hash) || activeRid());
  let idx = 0, ok = 0, failed = 0;
  const worker = async () => {
    while (idx < sids.length) {
      const sid = sids[idx++];
      const meta = snap.shards[sid] || {};
      try {
        const text = await httpText(meta.url, { timeoutMs: 20000, tries: 3 });
        await verifySha256(`分片 ${sid} `, text, meta.sha256);
        const payload = JSON.parse(text);
        mergeShard(payload, { defer: true });
        const saved = await persistShardCache(sid, payload, rid);
        if (!saved) throw new Error('分片本地缓存写入失败');
        ok += 1;
      } catch (e) {
        failed += 1;
        Shards.failed.set(sid, String((e && e.message) || e));
      }
      const done = ok + failed;
      Sync.progress = 0.86 + (done / sids.length) * 0.12;
      Sync.phase = `正在下载概念内容 ${done}/${sids.length}…`;
      syncBarUpdate();
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  buildIndexes();
  Shards.cached = await countShardCache(rid);
  return { total: sids.length, ok, failed };
}

const Sync = {
  running: false, phase: '', progress: 0, url: '', t0: 0,
  error: '', kind: '', result: null, probe: null,
  kernelOk: false, docsOk: false, staged: '',
};

/* 顶部细进度条：同步期间任何页面都可见 */
function syncBarUpdate() {
  let el = $('#syncbar');
  if (!Sync.running) { if (el) el.remove(); return; }
  if (!el) {
    el = h('div', { id: 'syncbar', class: 'syncbar' },
      h('div', { class: 'syncbar-track' }, h('div', { class: 'syncbar-fill' })),
      h('div', { class: 'syncbar-text' }));
    document.body.append(el);
  }
  el.querySelector('.syncbar-fill').style.width = Math.round(Sync.progress * 100) + '%';
  el.querySelector('.syncbar-text').textContent = Sync.phase || '正在同步…';
}

function closeAllSheets() {
  document.querySelectorAll('#sheetHost .sheet-mask').forEach((m) => m.remove());
}

/** v9.11：解析同步入口。入口可能是「版本清单」（含 kernel_url），也可能是旧的 kernel 直链。
    返回 { snap, kernelUrl, manifest }。 */
async function resolveSyncEntry(onProgress) {
  const isManifestEntry = Sync.url === SYNC_MANIFEST_URL || SYNC_MANIFEST_MIRRORS.includes(Sync.url);
  let text = null;
  let lastErr = null;
  const entryUrls = isManifestEntry
    ? [Sync.url, ...SYNC_MANIFEST_MIRRORS].filter((u, i, a) => u && a.indexOf(u) === i)
    : [Sync.url];
  for (let i = 0; i < entryUrls.length; i++) {
    const u = entryUrls[i];
    try {
      if (i > 0) {
        Sync.phase = `正在尝试备用清单通道 ${i}/${entryUrls.length - 1}…`;
        syncBarUpdate();
      }
      text = await httpText(u, { timeoutMs: isManifestEntry ? 6000 : 20000, tries: 1, onProgress });
      if (text != null) break;
    } catch (e) { lastErr = e; }
  }
  if (text == null) throw lastErr || new Error('同步链接不可达');
  let j;
  try { j = JSON.parse(text); } catch (e) { throw new Error('同步链接返回的内容不是有效 JSON'); }
  if (j && j.kernel_url && !j.meta) {
    const ku = String(j.kernel_url).trim();
    if (!/^https:\/\//.test(ku)) throw new Error('版本清单里的 kernel 地址不合法');
    if (!/^[0-9a-f]{64}$/i.test(String(j.kernel_sha256 || ''))) {
      throw new Error('版本清单缺少 kernel_sha256，无法校验主数据包，已拒绝写入');
    }
    Sync.phase = `版本清单 ${j.data_date || ''} · ${j.hash || ''} → 正在下载主数据包…`;
    syncBarUpdate();
    const kp = await httpPayload(ku, { timeoutMs: 20000, tries: 2, onProgress });
    await verifySha256('主数据包', kp.bytes, j.kernel_sha256);
    let kj;
    try { kj = JSON.parse(kp.text); } catch (e) { throw new Error('主数据包不是有效 JSON'); }
    validateKernel(kj);
    if (String(j.hash || '') !== String(kj.meta.hash || '')) {
      throw new Error(`版本清单 hash（${j.hash || '—'}）与主数据包 hash（${kj.meta.hash || '—'}）不一致`);
    }
    if (j.docs_sha256 && kj.meta.docs_sha256 && String(j.docs_sha256).toLowerCase() !== String(kj.meta.docs_sha256).toLowerCase()) {
      throw new Error('版本清单与主数据包的 docs_sha256 不一致');
    }
    kernelHashReady(kj);
    return { snap: kj, kernelUrl: ku, manifest: j };
  }
  const kp = await httpPayload(Sync.url, { timeoutMs: 20000, tries: 2, onProgress });
  let kj;
  try { kj = JSON.parse(kp.text); } catch (e) { throw new Error('主数据包不是有效 JSON'); }
  validateKernel(kj);
  kernelHashReady(kj);
  return { snap: kj, kernelUrl: Sync.url, manifest: null };
}

/** 点「同步」立刻返回，任务在后台跑；完成后弹窗告知 */
function startSync(url) {
  if (Sync.running) { toast('同步正在进行中', true); return; }
  url = (url || '').trim();
  if (!url) { toast('请先填写同步链接', true); return; }
  Sync.running = true;
  Sync.url = url;
  Sync.t0 = Date.now();
  Sync.progress = 0.02;
  Sync.phase = '正在连接服务器…';
  Sync.error = '';
  Sync.kind = '';
  Sync.result = null;
  Sync.kernelOk = false;
  Sync.docsOk = false;
  try {
    syncBarUpdate();
    closeAllSheets();
    renderSafe();
    toast('已开始同步，正在连接服务器…');
    runSync().catch((e) => {
      Sync.error = (e && e.message) || String(e);
      Sync.running = false;
      syncBarUpdate();
      renderSafe();
      toast(`同步失败：${Sync.error}`, true);
    });
  } catch (e) {
    Sync.error = (e && e.message) || String(e);
    Sync.running = false;
    syncBarUpdate();
    renderSafe();
    toast(`同步启动失败：${Sync.error}`, true);
  }
}

async function runSync(opts = {}) {
  const force = !!(opts && opts.force);
  let committed = false;
  try {
    Sync.phase = '正在连接服务器…';
    const onProg = (p) => {
      const ratio = Math.max(0, Math.min(1, Number(p) || 0));
      Sync.progress = 0.02 + ratio * 0.5;
      Sync.phase = ratio > 0
        ? `正在下载主数据包 ${Math.round(ratio * 100)}%…`
        : '正在连接服务器…';
      syncBarUpdate();
    };
    let res = null;
    try {
      res = await resolveSyncEntry(onProg);
    } catch (e) {
      /* 只有内置入口（清单）才兜底；用户自己填的自定义地址失败就报错，不悄悄换地址 */
      if (State.settings.syncUrlCustom === true) throw e;
      const cands = [];
      if (State.settings.lastKernelUrl) cands.push(State.settings.lastKernelUrl);
      if (FALLBACK_KERNEL_URL && !cands.includes(FALLBACK_KERNEL_URL)) cands.push(FALLBACK_KERNEL_URL);
      for (const u of cands) {
        try {
          Sync.phase = '版本清单不可达，尝试本机已知地址…';
          syncBarUpdate();
          const kp = await httpPayload(u, { timeoutMs: 20000, tries: 1, onProgress: onProg });
          const kj = validateKernel(JSON.parse(kp.text));
          kernelHashReady(kj);
          res = { snap: kj, kernelUrl: u, manifest: null, fallback: true };
          break;
        } catch (e2) { /* 试下一个 */ }
      }
      if (!res) throw e;
    }
    Sync.phase = '正在校验数据包…';
    Sync.progress = 0.55;
    syncBarUpdate();
    const snap = res.snap;
    Sync.kernelOk = true;

    /* 幂等守卫：同 hash 且正文包完整 → 不重写快照、不清分片缓存 */
    const g = await shouldSkipSameHash(snap.meta.hash, snap.shards, force);
    if (g.skip) {
      const cnt0 = (DB.meta && DB.meta.counts) || {};
      Sync.result = {
        stocks: DB.stocks.size, concepts: DB.concepts.size,
        links: cnt0.links_ths || 0, own: cnt0.links_own || 0,
        notes: DB.notes.size, events: DB.events.size,
        reports: DB.reports.size, reportsActive: [...DB.reports.values()].filter(liveReport).length,
        excerpts: excCount(), shards: Object.keys(DB.shards || {}).length,
        hash: g.st.hash, sec: Math.max(1, Math.round((Date.now() - (Sync.t0 || Date.now())) / 1000)),
        skipped: true, cached: g.st.cached, docsOk: g.st.docsReady,
        kernelUrl: res.kernelUrl || '', viaManifest: !!res.manifest, fallback: !!res.fallback,
      };
      Sync.docsOk = g.st.docsReady;
      Sync.phase = skipPhaseText(g.st);
      Sync.progress = 1;
      Sync.error = '';
      Sync.running = false;
      State.settings.lastKernelUrl = res.kernelUrl || '';
      if (res.manifest) {
        State.settings.lastManifestAt = nowStr();
        if (res.manifest.offline_url) State.settings.lastOfflineUrl = res.manifest.offline_url;
        if (res.manifest.data_date) State.settings.lastDataDate = res.manifest.data_date;
      }
      Store.set('settings', State.settings).catch(() => {});
      syncBarUpdate();
      renderSafe();
      toast(`已是最新（${g.st.hash}），未重复写入`);
      syncResultSheet(true);
      return;
    }

    /* ---- 事务开始：暂存 → 校验正文包 → 提交 ---- */
    await stageWrite(V8.STG_K, snap);
    const docsUrl = (snap.meta && snap.meta.docs_url) || '';
    let docs = null;
    if (docsUrl) {
      Sync.phase = '正在下载资料正文包…';
      Sync.progress = 0.55;
      syncBarUpdate();
      const dp = await httpPayload(docsUrl, {
        timeoutMs: 25000, tries: 2,
        onProgress: (p) => {
          const ratio = Math.max(0, Math.min(1, Number(p) || 0));
          Sync.progress = 0.55 + ratio * 0.27;
          Sync.phase = ratio > 0 ? `正在下载资料正文包 ${Math.round(ratio * 100)}%…` : '正在下载资料正文包…';
          syncBarUpdate();
        },
      });
      await verifySha256('资料正文包', dp.bytes, snap.meta.docs_sha256);
      const dtext = dp.text;
      docs = validateDocs(JSON.parse(dtext), snap, dtext);
      await stageWrite(V8.STG_D, docs);
      Sync.docsOk = true;
    } else {
      Sync.docsOk = Docs.loaded;
    }

    Sync.phase = '正在写入本地…';
    Sync.progress = 0.84;
    syncBarUpdate();
    /* 内存先应用：这一步失败也还没动磁盘，直接回滚即可 */
    const prevKernelHash = (DB.meta && DB.meta.hash) || '';
    applySnapshot(snap);
    if (docs) mergeDocs(docs);
    await commitStaged(snap, docs);
    committed = true;

    /* v9.3：概念内容随本次同步一次全部落地。旧 hash 的分片缓存一律作废，
       否则换了数据版本还读着上一版入选理由。 */
    await clearShardCache();
    const shardStat = await syncAllShards(snap);
    await cleanupOldBundles();

    /* 清单模式下 syncUrl 始终保留为清单入口，不写回 kernel 直链（下次才能自动跟上新数据） */
    State.settings.syncUrl = Sync.url;
    State.settings.lastKernelUrl = res.kernelUrl || '';
    if (res.manifest) {
      State.settings.lastManifestAt = nowStr();
      if (res.manifest.offline_url) State.settings.lastOfflineUrl = res.manifest.offline_url;
      if (res.manifest.data_date) State.settings.lastDataDate = res.manifest.data_date;
    }
    State.settings.lastMasterSyncAt = nowStr();
    State.settings.lastSync = State.settings.lastMasterSyncAt;   /* 兼容旧字段 */
    State.settings.lastHash = snap.meta.hash || '';
    if (docs) State.settings.lastDocsAt = nowStr();
    await Store.set('settings', State.settings);

    const cnt = snap.meta.counts || {};
    Sync.result = {
      stocks: DB.stocks.size,
      concepts: DB.concepts.size,
      links: cnt.links_ths || 0,
      own: cnt.links_own || 0,
      notes: DB.notes.size || cnt.notes || 0,
      events: DB.events.size,
      reports: DB.reports.size || cnt.reports || 0,
      reportsActive: [...DB.reports.values()].filter(liveReport).length,
      excerpts: excCount() || cnt.excerpts || 0,
      shards: Object.keys(snap.shards || {}).length,
      shardsTotal: shardStat.total,
      shardsOk: shardStat.ok,
      shardsFailed: shardStat.failed,
      hash: snap.meta.hash || '',
      sec: Math.max(1, Math.round((Date.now() - (Sync.t0 || Date.now())) / 1000)),
      docsOk: !!docs || Docs.loaded,
      prevHash: prevKernelHash,
      kernelUrl: res.kernelUrl || '',
      viaManifest: !!res.manifest,
      manifestHash: (res.manifest && res.manifest.hash) || '',
      fallback: !!res.fallback,
    };
    Sync.phase = (docs || !docsUrl) ? '同步完成（已就绪）' : '主数据包完成，资料正文包待下载';
    Sync.progress = 1;
    Sync.error = '';
    Sync.running = false;
    syncBarUpdate();
    renderSafe();
    reloadShardsIfNeeded();
    purgeStale({ noRender: true }).catch(() => { /* ignore */ });
    syncResultSheet(true);
  } catch (e) {
    if (!committed) {
      await stageClear();
      try { await reloadFromDisk(); } catch (e2) { /* 回滚失败也要把错误报出来 */ }
    }
    Sync.error = (e && e.message) || String(e);
    const m = Sync.error;
    Sync.kind = /超时|timed out|timeout|SocketTimeout/i.test(m) ? 'timeout'
      : /解析|resolve|UnknownHost|Failed to fetch|网络/i.test(m) ? 'dns'
        : /HTTP \d+/.test(m) ? 'http' : 'other';
    const short = /HTTP (\d+)/.test(m) ? `服务器返回 HTTP ${RegExp.$1}`
      : Sync.kind === 'timeout' ? '请求超时，服务器 20 秒内无响应'
        : Sync.kind === 'dns' ? '网络不可达或域名解析失败'
          : m;
    Sync.phase = `同步失败：${short}`;
    Sync.running = false;
    syncBarUpdate();
    renderSafe();
    /* 不允许静默失败：横幅 + toast + 结果弹层三处都有原因和下一步 */
    toast(`同步失败：${short}${committed ? '' : '（本地数据未改动）'}`, true);
    syncResultSheet(false);
  }
}

/** 同步结束后，如果当前正停在某个概念/股票上，把它需要的分片补拉一次 */
function reloadShardsIfNeeded() {
  const top = State.stack[State.stack.length - 1];
  if (!top) return;
  if (top.type === 'concept') {
    ensureShard(top.id).then(() => {
      const now = State.stack[State.stack.length - 1];
      if (now && now.type === 'concept' && now.id === top.id) renderSafe();
    });
  } else if (top.type === 'stock') {
    (IX.thsByCode.get(top.code) || []).slice(0, 3).forEach((cid) => {
      ensureShard(cid).then(() => {
        const now = State.stack[State.stack.length - 1];
        if (now && now.type === 'stock' && now.code === top.code) renderSafe();
      });
    });
  }
}

/** 结果弹窗：完成、未完成都要弹 */
function syncResultSheet(ok) {
  const body = h('div');
  if (ok) {
    const r = Sync.result;
    body.append(
      h('div', { class: 'hint', style: { padding: '0 4px 12px' } },
        `已完成，用时 ${r.sec} 秒。数据版本 ${r.hash || '—'}。`),
      group('本次同步', [
        infoRow('同步入口', r.viaManifest ? `版本清单（${r.manifestHash || '—'}）` : (r.fallback ? '本机已知兜底地址' : '自定义直链')),
        infoRow('股票', `${r.stocks} 只`),
        infoRow('概念', `${r.concepts} 个`),
        infoRow('概念关联', `${r.links} 条同花顺 + ${r.own} 条自有`),
        infoRow('资料 / 事件', `${r.notes} / ${r.events}`),
        infoRow('研报', `${r.reports || 0} 篇（在库 ${r.reportsActive != null ? r.reportsActive : r.reports || 0} 篇有效）`),
        infoRow('资料原文摘录', `${r.excerpts || 0} 条`),
        infoRow('资料正文包', r.docsOk ? '已就绪' : '未下载（研报与资料页为空）'),
        infoRow('概念内容', r.shardsFailed
          ? `${r.shardsTotal} 片 · ${r.shardsFailed} 片未下载（再同步一次即可补齐）`
          : `${r.shardsTotal || r.shards} 片已全部下载到本机`),
      ]),
      r.skipped
        ? h('div', { class: 'hint', style: { padding: '12px 4px 0' } },
          `本地已是同一版本（${r.hash}），未重复写入：快照与 ${r.shards} 片概念内容一个字节都没动，数据仍是原来的。如需整库重写，用「设置 → 导入数据文件」再选一次包并确认「仍然导入」。`)
        : h('div', { class: 'hint', style: { padding: '12px 4px 0' } },
          '整包校验通过后才切换生效版本；概念内容（概念与成分股入选理由）随本次同步一次全部落地，打开任何概念都不再联网。你在 App 内的编辑已保留。'),
    );
  } else {
    const advice = Sync.kind === 'dns'
      ? '域名解析失败：当前网络可能限制了该域名。可切到其他网络再试，或改用「导入数据文件」。'
      : Sync.kind === 'timeout'
        ? '连接超时：网络不稳定或该域名在当前网络下不可达。可点「网络自检」看具体卡在哪一步。'
        : Sync.kind === 'http'
          ? '服务器返回了错误状态，链接可能已过期。把同步链接换成我最新发你的那个再试。'
          : '可点「重试」再试一次。';
    body.append(
      h('div', { class: 'form-card' }, h('div', { class: 'f-col' },
        h('div', { class: 't1' }, '同步未完成'),
        h('div', { class: 't2', style: { marginTop: '6px', whiteSpace: 'pre-wrap' } }, Sync.error))),
      h('div', { class: 'hint', style: { padding: '12px 4px 0' } }, advice),
      h('div', { class: 'btn-row', style: { marginTop: '12px' } },
        h('button', { class: 'btn', onClick: () => { closeAllSheets(); runProbe(Sync.url); } }, '网络自检'),
        h('button', { class: 'btn primary', onClick: () => { closeAllSheets(); startSync(Sync.url); } }, '重试')),
    );
  }
  sheet({
    title: ok ? (Sync.result && Sync.result.skipped ? '已是最新，未重复写入' : '同步完成') : '同步未完成',
    body, plain: true,
    submitLabel: ok ? '知道了' : '关闭', hideCancel: true,
  });
}

/** 网络自检：域名解析、各地址连通性、完整请求耗时。分阶段实时刷新，不用等全部跑完 */
async function runProbe(url) {
  url = (url || State.settings.syncUrl || DEFAULT_SYNC).trim();
  if (!(window.Native && Native.probe)) { toast('当前环境不支持网络自检', true); return; }
  const st = { host: '', url, dns: null, dnsErr: '', tcp: [], http: null, httpErr: '', done: false };

  const body = h('div');
  const hostLine = infoRow('检测地址', url, true);
  const dnsBox = h('div');
  const tcpBox = h('div');
  const httpBox = h('div');
  body.append(
    group('域名解析', [hostLine, dnsBox]),
    group('连通性（TCP 443）', [tcpBox]),
    group('完整请求', [httpBox]),
  );
  const { el, close } = sheet({ title: '网络自检', body, plain: true, submitLabel: '关闭', hideCancel: true });

  const line = (k, v) => infoRow(k, v, true);
  const paintDns = () => {
    dnsBox.innerHTML = '';
    if (st.dnsErr) { dnsBox.append(line('结果', st.dnsErr)); return; }
    if (!st.dns) { dnsBox.append(line('结果', '正在解析…')); return; }
    dnsBox.append(
      line('主机', st.host),
      line('耗时', `${st.dns.ms} 毫秒`),
      line('地址', st.dns.dns.map((d) => `${d.ip}${d.v6 ? '（IPv6）' : '（IPv4）'}`).join('\n') || '—'),
    );
  };
  const paintTcp = () => {
    tcpBox.innerHTML = '';
    if (!st.tcp.length) { tcpBox.append(line('结果', '等待域名解析完成…')); return; }
    st.tcp.forEach((t) => tcpBox.append(line(t.ip, t.ok ? `可连通，${t.ms} 毫秒`
      : `不可达：${t.err || '超时'}（${t.ms} 毫秒）`)));
    if (!st.done && st.tcp.length < st.tcpTotal) tcpBox.append(line('进度', `已测 ${st.tcp.length} / ${st.tcpTotal}`));
  };
  const paintHttp = () => {
    httpBox.innerHTML = '';
    if (st.httpErr) { httpBox.append(line('结果', st.httpErr)); return; }
    if (!st.http) { httpBox.append(line('结果', '尚未执行')); return; }
    const hp = st.http;
    httpBox.append(
      line('结果', hp.ok ? `成功（HTTP ${hp.code}）` : `失败（HTTP ${hp.code}）`),
      line('实际连接', hp.ip || '—'),
      line('下载字节', `${hp.bytes} 字节`),
      line('耗时', `${hp.ms} 毫秒`),
    );
  };
  paintDns(); paintTcp(); paintHttp();

  const repaint = () => {
    if (!el.isConnected) return;
    paintDns(); paintTcp(); paintHttp();
  };

  try {
    await nativeStream('probe', [url], (o) => {
      if (o.stage === 'start') { st.host = o.host || ''; }
      else if (o.stage === 'dns') {
        if (o.ok) { st.dns = o; st.dnsErr = ''; }
        else { st.dnsErr = o.err || '域名解析失败'; }
      } else if (o.stage === 'tcp') {
        st.tcpTotal = o.total || 0;
        st.tcp.push(o);
      } else if (o.stage === 'http') {
        if (o.ok) { st.http = o; st.httpErr = ''; }
        else { st.httpErr = o.err || '请求失败'; }
      } else if (o.stage === 'done') {
        st.done = true;
        if (!o.ok && o.err && !st.httpErr) st.httpErr = o.err;
      }
      repaint();
    }, 240000);
  } catch (e) {
    st.httpErr = st.httpErr || String(e && e.message || e);
    st.done = true;
    repaint();
  }
  repaint();
}

function openSync() {
  const st = State.settings;
  const input = h('input', { value: st.syncUrl || DEFAULT_SYNC, placeholder: DEFAULT_SYNC, autocomplete: 'off' });
  const lastMaster = st.lastMasterSyncAt || st.lastSync || '';
  const status = h('div', { class: 'hint' },
    Sync.running ? `同步中：${Sync.phase}`
      : [lastMaster ? `基础数据 ${dateTime(lastMaster)}` : '尚未同步',
        st.lastDocsAt ? `资料正文 ${dateTime(st.lastDocsAt)}` : '',
        DB.meta && DB.meta.hash ? `版本 ${DB.meta.hash}` : ''].filter(Boolean).join(' · '));
  const body = h('div', null,
    h('div', { class: 'form-group' }, h('label', null, '同步链接（默认固定入口，无需更换）'),
      h('div', { class: 'form-card' }, h('div', { class: 'f-row' }, input)),
      status),
    h('div', { class: 'btn-row' },
      h('button', { class: 'btn', onClick: async () => {
        const t = await readClipboard();
        if (t) { input.value = t.trim(); } else toast('无法读取剪贴板，请长按输入框粘贴', true);
      } }, '粘贴'),
      h('button', { class: 'btn', onClick: () => { closeAllSheets(); runProbe(input.value.trim()); } }, '网络自检'),
      h('button', { class: 'btn primary', disabled: Sync.running,
        onClick: () => {
          const v = input.value.trim();
          State.settings.syncUrlCustom = !!v && v !== DEFAULT_SYNC;
          State.settings.syncUrl = v || DEFAULT_SYNC;
          Store.set('settings', State.settings);
          startSync(v);
        } }, Sync.running ? '同步中…' : '立即同步')),
    h('div', { class: 'hint', style: { padding: '0 4px 12px' } },
      '点「立即同步」后可关闭本窗口继续用 App，同步结束会弹窗告知结果。整包（含研报、资料正文与分片清单）校验通过后才切换生效版本，校验失败不会改动现有数据；App 内的编辑会保留并自动重放。'),
    h('div', { class: 'hint', style: { padding: '0 4px 12px' } },
      '上方链接是固定的「版本清单」入口：每次同步先读清单，自动拿到当天最新的数据包，平时不用改它；只有你自己粘贴了别的地址才会按自定义地址同步。'),
    h('div', { class: 'hint', style: { padding: '0 4px 12px' } },
      '一个版本覆盖全部内容：概念与成分股入选理由、资料与摘录、事件与时效提醒、研报与预测、行情与龙虎榜快照，同步一次即全部更新，不需要第二个入口。'),
    h('div', { class: 'btn-row' },
      h('button', { class: 'btn small', onClick: () => { closeAllSheets(); $('#fileInput')?.click(); } }, '改用本地文件导入')),
    h('div', { class: 'hint', style: { padding: '0 4px 12px' } },
      '本地文件导入是同一次同步的备用动作（网络受限或已下载离线包时使用），同样先校验再原子提交，不会产生第二份数据。'),
  );
  sheet({ title: '数据同步', body });
}

/* 写入 kernel/docs 的旧路径已拆开：
   - applySnapshot() 只负责「内存应用」（校验通过后由 runSync / 导入器调用）；
   - 落盘统一走 commitStaged()，先正文包后主包，最后切 active 指针。 */
function applySnapshot(snap) {
  const keep = Changes.ops;
  setData(snap);
  /* 快照整体替换后，旧的分片载入标记必须清空，否则同名分片会被判定「已载入」而不再合并 */
  if (typeof Shards !== 'undefined') {
    Shards.loaded.clear(); Shards.status.clear(); Shards.failed.clear(); Shards.loading.clear();
  }
  Docs.loaded = false;
  if (keep.length) applyOps(keep, { deferIndex: true });
  buildIndexes();
}

/* 迁移收尾：清掉 v4.1 的旧键（只动自己写的 snapshot / shard:* / shard_cache） */
async function cleanLegacyKeys() {
  try { await Store.del('snapshot'); } catch (e) { /* ignore */ }
  for (const prefix of ['shard:', 'shard7:']) {
    const legacy = await Store.keys(prefix);
    for (const k of legacy) { try { await Store.del(k); } catch (e) { /* ignore */ } }
  }
  try { await Store.del('shard_cache'); } catch (e) { /* ignore */ }
  try { await Store.del('active'); } catch (e) { /* ignore */ }
}

/* 资料正文包：启动空闲时读本地；本地没有（或与 kernel 不同版本）就按 kernel.meta.docs_url 下载一次 */
async function loadDocs(opts = {}) {
  if (Docs.loading && !opts.force) return Docs.loading;
  Docs.loading = (async () => {
    const rid = activeRid();
    const dkey = rid ? docsKeyFor(rid) : V7.D;
    let docs = opts.force ? null : await loadJsonGz(dkey);
    /* 本地这份正文包不属于当前 kernel（计数对不上）→ 当作没有，重新下载 */
    if (docs && !docsMatchesKernel(docs, DB.meta)) {
      try { await Store.del(dkey); } catch (e) { /* ignore */ }
      docs = null;
    }
    const url = (DB.meta && DB.meta.docs_url) || '';
    if (!docs && url && navigator.onLine !== false) {
      try {
        const p = await httpPayload(url, { timeoutMs: 25000, tries: 1 });
        if (DB.meta && DB.meta.docs_sha256) await verifySha256('资料正文包', p.bytes, DB.meta.docs_sha256);
        else if (DB.meta && DB.meta.hashes === 'sha256') throw new Error('主数据包缺少 docs_sha256 校验值');
        docs = validateDocs(JSON.parse(p.text), DB.meta, p.text);
        if (!docsMatchesKernel(docs, DB.meta)) throw new Error('正文包与主数据包版本不一致');
        /* 只有校验通过才落盘到当前 release 的 docs 键，失败不会覆盖已有内容 */
        if (rid) await saveJsonGz(docsKeyFor(rid), docs);
      } catch (e) { return null; }
    }
    if (!docs) return null;
    mergeDocs(docs);
    renderSafe();
    return docs;
  })().finally(() => { Docs.loading = null; });
  return Docs.loading;
}

/* 大文件走「原生下载到文件 + 分块读取」，避免 2MB 级字符串过 JS 桥（会静默失败） */
const CHUNK = 196608;

function b64ToBytes(b64) {
  const bin = atob(b64);
  const n = bin.length;
  const out = new Uint8Array(n);
  for (let i = 0; i < n; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function nativeCall(fn, args, timeoutMs) {
  return new Promise((res, rej) => {
    const id = 'cb' + Date.now() + Math.random().toString(36).slice(2, 7);
    window.__nativeCbs = window.__nativeCbs || {};
    const timer = setTimeout(() => {
      delete window.__nativeCbs[id];
      rej(new Error('请求超时'));
    }, timeoutMs);
    window.__nativeCbs[id] = (a, b) => {
      clearTimeout(timer);
      delete window.__nativeCbs[id];
      if (b === undefined) res(a); else res([a, b]);
    };
    try {
      Native[fn].apply(Native, args.concat([id]));
    } catch (e) {
      clearTimeout(timer);
      delete window.__nativeCbs[id];
      rej(new Error('原生接口调用失败：' + (e && e.message || e)));
    }
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function fetchTextViaFile(url, onProgress) {
  const name = 'dl_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
  let info;
  let lastErr = null;
  /* 偶发抖动重试两次；超时不重试（网络本身就慢，重试只会更久） */
  if (onProgress) onProgress(0.05, '正在连接服务器…');
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const raw = await nativeCall('fetchToFile', [url, name], 180000);
      info = typeof raw === 'string' ? JSON.parse(raw) : raw;
      if (info && info.ok) break;
      lastErr = new Error(info && info.err ? `下载失败：${info.err}`
        : `服务器返回 HTTP ${info ? info.code : '?'}${info && info.host ? '（' + info.host + '）' : ''}`);
      info = null;
    } catch (e) {
      lastErr = new Error(e && e.message || '下载失败');
      if (/超时/.test(lastErr.message)) break;
    }
    if (attempt < 2) await sleep(1500 * (attempt + 1));
  }
  if (!info || !info.ok) {
    try { Native.deleteFile(name); } catch (e) { /* 忽略 */ }
    throw lastErr || new Error('下载失败');
  }
  try {
    const size = Native.fileSize(name);
    if (!(size > 0)) throw new Error('下载内容为空');
    if (onProgress) onProgress(0.6, `正在载入数据（${(size / 1048576).toFixed(1)} MB）…`);
    const bin = new Uint8Array(size);
    for (let off = 0; off < size; off += CHUNK) {
      const b64 = Native.readChunkBase64(name, off, Math.min(CHUNK, size - off));
      if (!b64) throw new Error(`读取中断（${off}/${size} 字节）`);
      bin.set(b64ToBytes(b64), off);
      if (onProgress) onProgress(0.6 + 0.35 * Math.min(1, (off + CHUNK) / size), '正在载入数据…');
    }
    return new TextDecoder('utf-8').decode(bin);
  } finally {
    try { Native.deleteFile(name); } catch (e) { /* 忽略 */ }
  }
}

/* 分阶段回调：同一 cbId 多次回报，直到收到 done */
function nativeStream(fn, args, onChunk, timeoutMs) {
  return new Promise((res, rej) => {
    const id = 'cb' + Date.now() + Math.random().toString(36).slice(2, 7);
    window.__nativeCbs = window.__nativeCbs || {};
    const timer = setTimeout(() => {
      delete window.__nativeCbs[id];
      rej(new Error('请求超时'));
    }, timeoutMs);
    window.__nativeCbs[id] = (a) => {
      let o;
      try { o = typeof a === 'string' ? JSON.parse(a) : a; } catch (e) { return; }
      if (!o) return;
      try { onChunk(o); } catch (e) { /* 渲染失败不影响流程 */ }
      if (o.stage === 'done') {
        clearTimeout(timer);
        delete window.__nativeCbs[id];
        res(o);
      }
    };
    try {
      Native[fn].apply(Native, args.concat([id]));
    } catch (e) {
      clearTimeout(timer);
      delete window.__nativeCbs[id];
      rej(new Error('原生接口调用失败：' + (e && e.message || e)));
    }
  });
}

/* ------------------------------------------------------------ 网络下载（v3.4）
   真机结论：原生桥 fetchToFile 走到 302 跳转（p6-flow-sign.byteimg.com）后既不返回也不超时，
   同步会永久停在「正在连接服务器… 6%」然后静默把 running 置 false；而 WebView 自己的
   fetch 打同一地址是 200 / 521ms。所以主下载路径改成 fetch + AbortController，
   原生桥只作兜底，且兜底必须有硬超时，绝不允许无超时挂着。 */
const NET_TIMEOUT_MS = 20000;
const NATIVE_FALLBACK_MS = 8000;

/** fetch 下载成字节（带超时与重试）。错误信息一定带 URL，方便真机定位。 */
async function httpBuffer(url, opts = {}) {
  const timeoutMs = opts.timeoutMs || NET_TIMEOUT_MS;
  const tries = Math.max(1, opts.tries || 2);
  const onP = opts.onProgress;
  let lastErr = null;
  /* 设备离线时不必等超时：直接给「网络不可达」，满足「8 秒内必须有明确失败提示」 */
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    throw new Error(`网络不可达：设备当前离线（${url}）`);
  }
  const connectMs = opts.connectMs || 8000;
  for (let attempt = 1; attempt <= tries; attempt++) {
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    let aborted = false;
    let timer = null;
    const arm = (ms) => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        aborted = true;
        try { if (ctrl) ctrl.abort(); } catch (e) { /* 忽略 */ }
      }, ms);
    };
    arm(connectMs);
    try {
      const res = await fetch(url, { cache: 'no-store', signal: ctrl ? ctrl.signal : undefined });
      /* 拿到响应头后，把时限放宽到整体下载时限 */
      arm(timeoutMs);
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const total = Number(res.headers.get('content-length') || 0);
      let bytes;
      if (res.body && typeof res.body.getReader === 'function' && total > 0) {
        const reader = res.body.getReader();
        const chunks = [];
        let got = 0;
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          chunks.push(value);
          got += value.length;
          if (onP) onP(total ? Math.min(1, got / total) : 0);
        }
        bytes = new Uint8Array(got);
        let off = 0;
        for (const c of chunks) { bytes.set(c, off); off += c.length; }
      } else {
        bytes = new Uint8Array(await res.arrayBuffer());
      }
      clearTimeout(timer);
      if (!bytes.length) throw new Error('下载内容为空');
      if (onP) onP(1);
      return bytes;
    } catch (e) {
      clearTimeout(timer);
      const msg = String((e && e.message) || e);
      const isTimeout = aborted || /abort/i.test(msg) || /timeout|timed out/i.test(msg);
      lastErr = new Error(isTimeout
        ? `连接超时：${url}（${connectMs}ms 内没有响应）`
        : `下载失败：${url}（${msg}）`);
      if (attempt < tries) await sleep(500 * attempt);
    }
  }
  throw lastErr || new Error(`下载失败：${url}`);
}

/** 按文件头判断 gzip；优先用内建 DecompressionStream，内核不支持时才抛（交给原生兜底） */
async function bytesToText(bytes) {
  const isGz = bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
  if (!isGz) return new TextDecoder('utf-8').decode(bytes);
  if (typeof DecompressionStream === 'function') {
    try {
      const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
      return await new Response(stream).text();
    } catch (e) { /* 落到下面的兜底 */ }
  }
  throw new Error('当前内核不支持 gzip 解压');
}

/** 原生桥兜底：8 秒硬超时（原生调用本身可能永不返回，必须 Promise.race） */
async function httpTextNative(url, onProgress) {
  if (!(window.Native && Native.fetchToFile)) throw new Error('原生下载不可用');
  let timer = null;
  const guard = new Promise((_, rej) => {
    timer = setTimeout(() => rej(new Error('备用通道超时（8 秒无响应）')), NATIVE_FALLBACK_MS);
  });
  try {
    return await Promise.race([fetchTextViaFile(url, onProgress), guard]);
  } finally {
    clearTimeout(timer);
  }
}

/** 下载并解压成文本：fetch 为主；fetch 失败才用原生桥兜底（8s 硬超时） */
async function httpText(url, opts = {}) {
  let bytes = null;
  let firstErr = null;
  try {
    bytes = await httpBuffer(url, opts);
  } catch (e) {
    firstErr = e;
  }
  if (bytes) {
    try {
      return await bytesToText(bytes);
    } catch (e) {
      firstErr = firstErr || e;
    }
  }
  try {
    if (typeof opts.legacyProgress === 'function') opts.legacyProgress(0.05, '正在改用备用通道…');
    return await httpTextNative(url, opts.legacyProgress);
  } catch (e2) {
    throw new Error(`${firstErr ? firstErr.message : '下载失败'}；备用通道也失败：${(e2 && e2.message) || e2}`);
  }
}

/** v9.14：下载后拿到「明文文本 + 明文 UTF-8 字节」，供 sha256 校验（复核第 2 项）。
    fetch 主路径与原生兜底都落到同一份明文，校验口径与导出端一致（明文 JSON 的 UTF-8 字节）。 */
async function httpPayload(url, opts = {}) {
  let bytesRaw = null;
  let firstErr = null;
  try {
    bytesRaw = await httpBuffer(url, opts);
  } catch (e) {
    firstErr = e;
  }
  if (bytesRaw) {
    try {
      const text = await bytesToText(bytesRaw);
      return { text, bytes: new TextEncoder().encode(text) };
    } catch (e) {
      firstErr = firstErr || e;
    }
  }
  try {
    if (typeof opts.legacyProgress === 'function') opts.legacyProgress(0.05, '正在改用备用通道…');
    const text = await httpTextNative(url, opts.legacyProgress);
    if (typeof text !== 'string') throw new Error('备用通道未返回文本');
    return { text, bytes: new TextEncoder().encode(text) };
  } catch (e2) {
    throw new Error(`${firstErr ? firstErr.message : '下载失败'}；备用通道也失败：${(e2 && e2.message) || e2}`);
  }
}

async function fetchText(url, onProgress) {
  /* 兼容旧调用：一律走 httpText 主路径（原生 fetchUrl 桥已废弃，旧代码的 return 之后还有
     一段永远执行不到的分支，本次删掉，审查报告 3.17） */
  if (onProgress) onProgress(0.02, '正在连接服务器…');
  return httpText(url, { legacyProgress: onProgress });
}
window.__nativeCb = function (id, a, b) {
  const cb = (window.__nativeCbs || {})[id];
  if (cb) cb(a, b);
};

async function readClipboard() {
  if (window.Native && Native.readClipboard) {
    try { return Native.readClipboard() || ''; } catch (e) { return ''; }
  }
  try { return await navigator.clipboard.readText(); } catch (e) { return ''; }
}

function saveText(name, text) {
  if (window.Native && Native.saveFile) {
    const r = Native.saveFile(name, text);
    toast(r || '已保存');
    return;
  }
  const a = h('a', { href: URL.createObjectURL(new Blob([text], { type: 'application/json' })), download: name });
  document.body.append(a); a.click(); a.remove();
  toast('已导出 ' + name);
}

function exportChanges() {
  if (!Changes.count()) { toast('暂无本地编辑'); return; }
  saveText(`stockdb-changes-${todayStr()}.json`, JSON.stringify(Changes.payload(), null, 2));
}
function exportBackup() {
  const snap = serialize();
  saveText(`stockdb-backup-${todayStr()}.json`, JSON.stringify(snap));
}
function serialize() {
  const arr = (m) => [...m.values()];
  const exc = (typeof EXC !== 'undefined' && EXC.toSnapshot)
    ? EXC.toSnapshot()
    : { excerpts: DB.excerpts || [], excerpt_stocks: DB.excerpt_stocks || [], excerpt_concepts: DB.excerpt_concepts || [] };
  /* EXC 只回写契约字段；备份里把原始记录自带的附加字段（如 created_at / updated_at）补回去 */
  const rawExc = new Map((DB.excerpts || []).map((x) => [String(x && x.id), x]));
  const excList = (exc.excerpts || []).map((x) => ({ ...(rawExc.get(String(x && x.id)) || {}), ...x }));
  return {
    meta: { ...DB.meta, exported_from: 'app', exported_at: nowStr() },
    stocks: arr(DB.stocks), concepts: arr(DB.concepts), links: DB.links, link_history: DB.linkHistory,
    concept_relations: DB.conceptRelations, industries: arr(DB.industries), stock_industries: DB.stockIndustries,
    chain: DB.chain, business: DB.business, financials: DB.financials, metrics: DB.metrics,
    notes: arr(DB.notes), note_stocks: DB.note_stocks, note_concepts: DB.note_concepts,
    events: arr(DB.events), event_stocks: DB.event_stocks, event_concepts: DB.event_concepts,
    reports: arr(DB.reports), report_stocks: DB.report_stocks, report_concepts: DB.report_concepts,
    views: DB.views, stock_relations: DB.relations, sources: arr(DB.sources), tags: arr(DB.tags),
    entity_tags: DB.entityTags, ai_analyses: DB.ai, batches: DB.batches, changelog: DB.changelog, conflicts: DB.conflicts,
    ths_index: DB.thsIndex, shards: DB.shards,
    excerpts: excList, excerpt_stocks: exc.excerpt_stocks || [], excerpt_concepts: exc.excerpt_concepts || [],
  };
}

/* 数据文件导入（手动通道，v6.2 起不再是研报主路径）。
   按内容判断，不看文件名：解压后逐行解析。
   - 第 1 行含 ops → 本地编辑 / 研报补丁包（先整套校验 + 预览，再原子提交）；
   - 第 1 行是 kernel（含 stocks / kind=kernel）→ 与同步走同一套事务：校验整包 → 暂存 → 内存应用 → 提交。
   两遍读流：第一遍只校验不落盘，第二遍才写；任何一行坏掉都不动现有数据。 */
let lastSkip = { hash: '', at: 0 };

/* ------------------------------------------------------------ 导入包校验 */
const REPORT_TYPES = new Set(['first_coverage', 'company_deep', 'earnings_review', 'industry_deep', 'strategy', 'morning_meeting', 'company', 'earnings', 'industry', 'morning', 'weekly', 'other']);
/* 老包/新口径的统一映射：筛选与展示都走这里，避免同一类报告因为字段写法不同而被筛掉 */
const REPORT_TYPE_ALIAS = {
  company: 'company_deep', earnings: 'earnings_review', industry: 'industry_deep',
  morning: 'morning_meeting', weekly: 'other',
};
const normReportType = (t) => {
  const v = String(t || '').trim();
  if (!v) return 'other';
  return REPORT_TYPE_ALIAS[v] || v;
};
const ACCESS_LEVELS = new Set(['public_metadata', 'licensed_fulltext', 'link_only', 'restricted']);
const PARSE_STATUS = new Set(['parsed', 'partial', 'needs_review', 'failed']);
const ROLES = new Set(['primary', 'material', 'incidental']);
const REPORT_TYPE_LABEL = {
  first_coverage: '首次覆盖', company_deep: '公司深度', earnings_review: '业绩点评',
  industry_deep: '行业深度', strategy: '策略', morning_meeting: '晨会纪要',
  company: '公司深度', earnings: '业绩点评', industry: '行业深度',
  morning: '晨会纪要', weekly: '周报', other: '其他',
};
const REPORT_TYPE_ORDER = ['first_coverage', 'company_deep', 'earnings_review', 'industry_deep', 'strategy', 'morning_meeting', 'other'];
const ACCESS_LABEL = {
  public_metadata: '仅公开元数据', licensed_fulltext: '授权全文',
  link_only: '仅原文链接', restricted: '全文受限',
};
const PARSE_LABEL = { parsed: '已解析', partial: '部分解析', needs_review: '待复核', failed: '解析失败' };
const METRIC_LABEL = { rating: '评级', target_price: '目标价', revenue: '营收', net_profit: '净利润', eps: 'EPS' };
const CODE_RE = /^\d{6}\.(SH|SZ|BJ)$/;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function safeUrl(u) {
  if (u == null || u === '') return null;
  const s = String(u).trim();
  if (!/^https?:\/\//i.test(s)) throw new Error('链接只允许 http/https：' + s.slice(0, 40));
  return s;
}
function safeText(v, max) {
  if (v == null) return '';
  const s = String(v);
  return max && s.length > max ? s.slice(0, max) : s;
}

/** 研报对象校验：返回错误字符串或 null */
function validateReportPayload(d, where) {
  if (!d.title || !String(d.title).trim()) return `${where}：标题必填`;
  if (d.date && !DATE_RE.test(String(d.date))) return `${where}：date 不是 YYYY-MM-DD（${d.date}）`;
  if (d.published_at && Number.isNaN(readTs(d.published_at))) return `${where}：published_at 无法解析（${d.published_at}）`;
  if (d.collected_at && Number.isNaN(readTs(d.collected_at))) return `${where}：collected_at 无法解析`;
  try { safeUrl(d.url); } catch (e) { return `${where}：${e.message}`; }
  if (d.report_type && !REPORT_TYPES.has(String(d.report_type))) return `${where}：report_type 不在枚举内（${d.report_type}）`;
  if (d.access_level && !ACCESS_LEVELS.has(String(d.access_level))) return `${where}：access_level 不在枚举内`;
  if (d.parse_status && !PARSE_STATUS.has(String(d.parse_status))) return `${where}：parse_status 不在枚举内`;
  if (d.target_price != null && d.target_price !== '' && isNaN(Number(d.target_price))) return `${where}：target_price 不是数字`;
  const cov = Array.isArray(d.coverage) ? d.coverage
    : (Array.isArray(d.stocks) ? d.stocks : []);
  for (const s of cov) {
    const code = (s && typeof s === 'object') ? s.code : s;
    if (!code) continue;
    if (!CODE_RE.test(String(code))) return `${where}：股票代码格式不对（${code}）`;
    if (!DB.stocks.has(code)) return `${where}：库里没有这只股票（${code}）`;
    if (s && typeof s === 'object' && s.role && !ROLES.has(String(s.role))) return `${where}：关联角色不在枚举内（${s.role}）`;
  }
  if (Array.isArray(d.forecasts)) {
    for (const f of d.forecasts) {
      if (!f || !f.fiscal_year) return `${where}：预测缺少 fiscal_year`;
      for (const k of ['revenue', 'net_profit', 'eps', 'pe']) {
        if (f[k] != null && f[k] !== '' && isNaN(Number(f[k]))) return `${where}：预测 ${k} 不是数字`;
      }
    }
  }
  return null;
}

/** ops 包整套校验：不通过就一条都不提交 */
function validateOpsPack(ops) {
  if (!Array.isArray(ops) || !ops.length) throw new Error('ops 包为空');
  if (ops.length > 5000) throw new Error(`一次最多导入 5000 条操作（本包 ${ops.length} 条）`);
  const bad = [];
  const out = [];
  const seenOp = new Set();
  const seenRep = new Set();
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i] || {};
    const where = `第 ${i + 1} 条`;
    const kind = String(op.op || 'upsert').toLowerCase();
    const table = op.table;
    const d = op.data || {};
    if (!OP_TABLES.has(table)) { bad.push(`${where}：不支持的表 ${table || '(空)'}`); continue; }
    if (kind !== 'upsert' && kind !== 'delete' && kind !== 'verify') { bad.push(`${where}：不支持的操作 ${kind}`); continue; }
    if (kind !== 'verify' && (!d || typeof d !== 'object')) { bad.push(`${where}：缺少 data`); continue; }
    if (table === 'reports' && kind === 'upsert') {
      const err = validateReportPayload(d, where);
      if (err) { bad.push(err); continue; }
      const rid = String(d.id != null ? d.id : d.title + '|' + (d.date || ''));
      if (seenRep.has(rid)) { bad.push(`${where}：同一包里重复的研报 id（${rid}）`); continue; }
      seenRep.add(rid);
    }
    if (op.op_id && seenOp.has(op.op_id)) continue;     /* 包内自身重复：静默去重 */
    if (op.op_id) seenOp.add(op.op_id);
    out.push({ ...op, op: kind });
  }
  return { ops: out, bad };
}

/** 预览统计：新增 / 更新 / 重复 / 涉及股票概念 / 待复核 */
function summarizeOps(ops) {
  const s = { total: ops.length, create: 0, update: 0, dup: 0, del: 0, verify: 0, pending: 0, stocks: new Set(), concepts: new Set(), reports: 0 };
  for (const op of ops) {
    const d = op.data || {};
    if (op.op === 'delete') { s.del += 1; continue; }
    if (op.op === 'verify') { s.verify += 1; continue; }
    if (op.table === 'reports') {
      s.reports += 1;
      const id = String(d.id != null ? d.id : '');
      const old = id ? DB.reports.get(id) : null;
      if (!old) s.create += 1;
      else if (d.content_hash && old.content_hash && d.content_hash === old.content_hash) s.dup += 1;
      else s.update += 1;
      if (d.parse_status === 'needs_review' || d.review_status === 'pending') s.pending += 1;
      const cov = Array.isArray(d.coverage) ? d.coverage : (d.stocks || []);
      for (const x of cov) { const c = (x && typeof x === 'object') ? x.code : x; if (c) s.stocks.add(String(c)); }
      const cids = Array.isArray(d.concepts) ? d.concepts : (d.concept_ids || []);
      for (const c of cids) { const cid = (c && typeof c === 'object') ? (c.cid != null ? c.cid : c.id) : c; if (cid != null) s.concepts.add(String(cid)); }
    } else {
      if (d.id != null && mapGet({ has: () => false }, d.id)) s.update += 1; else s.create += 1;
    }
  }
  return s;
}

/** 预览弹层：返回 Promise<boolean>，只有点「确认导入」才是 true */
function askImportPreview(sum) {
  return new Promise((resolve) => {
    let answered = false;
    const answer = (v) => { if (!answered) { answered = true; resolve(v); } };
    const lines = [
      infoRow('研报', `${sum.reports} 篇（新增 ${sum.create} / 更新 ${sum.update} / 重复 ${sum.dup}）`),
      infoRow('涉及股票', `${sum.stocks.size} 只`),
      infoRow('涉及概念', `${sum.concepts.size} 个`),
      infoRow('待复核', `${sum.pending} 篇`),
      infoRow('删除 / 核验', `${sum.del} / ${sum.verify} 条`),
    ];
    const body = h('div', { class: 'form-group' },
      h('p', { class: 'hint', style: { padding: '4px 4px 10px', lineHeight: '1.7' } },
        '整套校验已通过：包内每条记录的表名、字段、股票代码与链接都合规。确认后一次性写入，中途失败不会留下半套数据。'),
      group('本次导入', lines));
    sheet({
      title: '导入预览',
      body,
      submitLabel: '确认导入',
      onSubmit: () => { answer(true); return true; },
      onCancel: () => answer(false),
    });
  });
}

async function importDataFile(file, isGz, opts = {}) {
  const openStream = async () => {
    let st = file.stream();
    if (isGz) st = st.pipeThrough(new DecompressionStream('gzip'));
    return st;
  };
  return importStream(openStream, opts);
}

/** 逐行读流；onLine 返回 false 表示提前结束 */
async function eachLine(stream, onLine) {
  const reader = stream.getReader();
  const dec = new TextDecoder('utf-8');
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    if (buf.length > MAX_LINE_CHARS) throw new Error('单行内容过大（疑似压缩炸弹），已中止导入');
    let k;
    while ((k = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, k);
      buf = buf.slice(k + 1);
      if (await onLine(line) === false) { try { await reader.cancel(); } catch (e) { /* ignore */ } return; }
    }
  }
  buf += dec.decode();
  if (buf.trim()) await onLine(buf);
}

/**
 * 第一遍：只读不写，产出清单。
 * 返回 {kind:'ops', ops} 或 {kind:'snapshot', kernel, docs, shards, skipped}
 */
async function scanImportPackage(openStream, opts = {}) {
  const force = !!(opts && opts.force);
  let kernel = null, docs = null, ops = null, skipped = null, lines = 0, shards = 0;
  await eachLine(await openStream(), async (line) => {
    const t = line.trim();
    if (!t) return true;
    lines += 1;
    if (lines > MAX_IMPORT_LINES) throw new Error(`导入包行数超过上限 ${MAX_IMPORT_LINES}，已中止`);
    let obj;
    try { obj = JSON.parse(t); } catch (e) {
      throw new Error(`第 ${lines} 行不是合法 JSON（${(e && e.message) || e}）`);
    }
    if (!kernel && !ops && obj && obj.ops) { ops = obj.ops; return false; }
    if (!kernel && !ops) {
      kernel = validateKernel(obj);
      kernelHashReady(kernel);
      const g = await shouldSkipSameHash(kernel.meta.hash, kernel.shards, force);
      if (g.skip) { skipped = g.st; return false; }
      return true;
    }
    if (obj && (obj.kind === 'docs' || (obj.notes && obj.excerpts))) {
      if (docs) throw new Error('包里有不止一份资料正文包');
      await verifySha256('资料正文包', t, kernel.meta.docs_sha256);
      docs = validateDocs(obj, kernel, t);
      return true;
    }
    if (obj && obj.shard) { shards += 1; return true; }
    throw new Error(`第 ${lines} 行既不是分片也不是正文包（kind=${obj && obj.kind}）`);
  });
  if (skipped) return { kind: 'skipped', st: skipped, hash: skipped.hash };
  if (ops) return { kind: 'ops', ops };
  if (!kernel) throw new Error('文件内容为空');
  return { kind: 'snapshot', kernel, docs, shards };
}

/** 第二遍（仅 snapshot）：真正写入。写盘走 staging，提交点在 commitStaged */
async function applySnapshotPackage(openStream, plan) {
  const kernel = plan.kernel;
  let docs = plan.docs;
  const rid = String(kernel.meta.hash);
  const prevActive = activeRid();
  let shards = 0, docsSeen = 0;
  const written = new Set();
  Sync.running = true;
  Sync.progress = 0.03;
  Sync.phase = '正在读取文件…';
  syncBarUpdate();
  try {
    await eachLine(await openStream(), async (line) => {
      const t = line.trim();
      if (!t) return true;
      const obj = JSON.parse(t);
      if (obj && obj.shard) {
        const sid = String(obj.shard);
        const km = (kernel.shards || {})[sid];
        if (!km || !km.sha256) throw new Error(`分片 ${sid} 缺少 sha256 校验值，已中止导入`);
        await verifySha256(`分片 ${sid} `, t, km.sha256);
        if (mergeShard(obj, { defer: true })) shards += 1;
        /* 校验通过才落盘到新 release 的分片命名空间；写失败直接中止（复核第 2、10、11 项） */
        if (!(await persistShardCache(sid, obj, rid))) throw new Error(`分片 ${sid} 本地缓存写入失败（存储空间可能不足）`);
        written.add(sid);
        await lruTouch(sid);
        Sync.progress = Math.min(0.92, 0.06 + shards * 0.019);
        Sync.phase = `正在导入板块理由 ${shards} / ${Object.keys(kernel.shards || {}).length}…`;
        syncBarUpdate();
        if (shards % 4 === 0) buildIndexes();
        return true;
      }
      if (obj && (obj.kind === 'docs' || (obj.notes && obj.excerpts))) {
        await verifySha256('资料正文包', t, kernel.meta.docs_sha256);
        docsSeen += 1;
        return true;
      }
      return true;
    });
    buildIndexes();
    applySnapshot(kernel);
    if (docs) mergeDocs(docs);
    await commitStaged(kernel, docs);
    await cleanLegacyKeys();
    await clearShardCache();          /* 只保留刚提交的 release_id 的分片 */
    await cleanupOldBundles();
    Shards.cached = await countShardCache(rid);
    Sync.running = false;
    Sync.progress = 1;
    Sync.phase = `导入完成（${(kernel.meta && kernel.meta.hash) || '—'} · ${shards} 片）`;
    Sync.error = '';
    syncBarUpdate();
    return {
      kind: 'snapshot', stocks: DB.stocks.size, concepts: DB.concepts.size,
      docs: docsSeen, excerpts: excCount(), notes: DB.notes.size, reports: DB.reports.size,
      shards, cacheFailed: Shards.cacheFailed || 0,
    };
  } catch (e) {
    /* 回滚：清暂存；只清掉本次为目标 release 写的键，active 指针从未切换，旧版继续可用 */
    await stageClear();
    if (rid !== prevActive) {
      for (const sid of written) { try { await Store.del(V7.S(sid, rid)); } catch (err) { /* ignore */ } }
      try { await Store.del(kernelKeyFor(rid)); await Store.del(docsKeyFor(rid)); } catch (err) { /* ignore */ }
    }
    try { await reloadFromDisk(); } catch (err) { /* ignore */ }
    Sync.running = false;
    throw e;
  }
}

/** 导入主流程：两遍读流 + 预览 + 原子提交 */
async function importStream(openStream, opts = {}) {
  const plan = await scanImportPackage(openStream, opts);

  if (plan.kind === 'skipped') {
    Sync.running = false;
    Sync.progress = 1;
    Sync.phase = skipPhaseText(plan.st);
    syncBarUpdate();
    return { kind: 'skipped', hash: plan.hash, total: plan.st.total, cached: plan.st.cached };
  }

  if (plan.kind === 'ops') {
    const { ops, bad } = validateOpsPack(plan.ops);
    if (bad.length) {
      throw new Error(`校验未通过（${bad.length} 处），一条都没写入：${bad.slice(0, 3).join('；')}`);
    }
    /* op_id 已在队列里的直接跳过：重复导入同一份补丁不会堆积 */
    const fresh = ops.filter((o) => !(o.op_id && Changes.has(o.op_id)));
    const dupIds = ops.length - fresh.length;
    if (!fresh.length) {
      toast(`这 ${ops.length} 条操作都已导入过（按 op_id 去重），未重复写入`);
      return { kind: 'ops', ops: 0, dup: dupIds };
    }
    const sum = summarizeOps(fresh);
    const ok = await askImportPreview(sum);
    if (!ok) { toast('已取消导入，数据未改动'); return { kind: 'ops', ops: 0, cancelled: true }; }

    /* 提交点：先落盘队列，再改内存；中途失败回滚内存与队列 */
    const before = Changes.ops.length;
    Changes.ops = Changes.ops.concat(fresh);
    const saved = await persistChanges();
    if (!saved) {
      Changes.ops = Changes.ops.slice(0, before);
      throw new Error('本地保存失败（存储空间不足），未写入');
    }
    const res = applyOps(fresh);
    if (res.failed) {
      Changes.ops = Changes.ops.slice(0, before);
      await persistChanges();
      await reloadFromDisk();
      throw new Error(`有 ${res.failed} 条无法应用（${res.errors[0] || ''}），已全部撤销`);
    }
    buildIndexes();
    State.settings.lastReportImportAt = nowStr();
    await Store.set('settings', State.settings);
    renderSafe();
    return { kind: 'ops', ops: fresh.length, dup: dupIds, sum };
  }

  return applySnapshotPackage(openStream, plan);
}

/** 直接按地址导入离线全量包：下载成 Blob（两遍读流要用两次），再走同一套事务 */
async function importFromUrl(url, opts = {}) {
  url = (url || '').trim();
  const force = !!(opts && opts.force);
  if (!url) { toast('请先填写离线包地址', true); return; }
  if (Sync.running) { toast('正在同步或导入中，请稍候', true); return; }
  Sync.running = true;
  Sync.t0 = Date.now();
  Sync.progress = 0.02;
  Sync.phase = '正在下载离线全量包…';
  Sync.error = '';
  syncBarUpdate();
  closeAllSheets();
  render();
  const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = setTimeout(() => { try { if (ctrl) ctrl.abort(); } catch (e) { /* 忽略 */ } }, 120000);
  try {
    const bytes = await httpBuffer(url, {
      timeoutMs: 90000, tries: 2,
      onProgress: (p) => {
        Sync.progress = 0.02 + Math.max(0, Math.min(1, p)) * 0.3;
        Sync.phase = `正在下载离线全量包 ${Math.round(p * 100)}%…`;
        syncBarUpdate();
      },
    });
    const isGz = bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
    const blob = new Blob([bytes]);
    const openStream = async () => {
      let st = blob.stream();
      if (isGz) {
        if (typeof DecompressionStream !== 'function') throw new Error('当前内核不支持 gzip 解压');
        st = st.pipeThrough(new DecompressionStream('gzip'));
      }
      return st;
    };
    const r = await importStream(openStream, { force });
    if (r.kind === 'skipped') {
      /* 同 hash：不写库。再点一次同一个入口 = 明确想重写 → 弹确认，确认后才 force */
      const again = lastSkip.hash && lastSkip.hash === r.hash && (Date.now() - lastSkip.at) < 180000;
      lastSkip = { hash: r.hash, at: Date.now() };
      if (again) { confirmForceImport(() => importFromUrl(url, { force: true })); return; }
      toast(`本地已是同一版本（${r.hash}），已跳过写入；再点一次可强制重写`);
      return;
    }
    if (r.kind === 'ops') {
      if (r.cancelled) return;
      toast(r.ops ? `已导入 ${r.ops} 条编辑${r.dup ? `（跳过重复 ${r.dup} 条）` : ''}` : '没有新的操作');
      return;
    }
    const extra = r.shards ? ` / ${r.shards} 个板块理由` : '';
    const exc = r.excerpts ? ` / ${r.excerpts} 段资料摘录` : '';
    toast(`已导入：${r.stocks} 只股票 / ${r.concepts} 个概念${extra}${exc}`);
    State.settings.lastMasterSyncAt = nowStr();
    State.settings.lastSync = State.settings.lastMasterSyncAt;
    State.settings.lastHash = DB.meta.hash || '';
    await Store.set('settings', State.settings);
    preloadShards().catch(() => { /* 后台补分片 */ });
  } catch (e) {
    Sync.running = false;
    const msg = (e && e.message) || String(e);
    Sync.error = msg;
    Sync.phase = `导入失败：${msg}`;
    syncBarUpdate();
    toast(`导入失败：${msg}`, true);
  } finally {
    clearTimeout(timer);
    if (Sync.running) { Sync.running = false; syncBarUpdate(); }
    renderSafe();
  }
}

function confirmForceImport(onForce) {
  sheet({
    title: '本地已是同一版本',
    body: h('div', { class: 'form-group' },
      h('p', { class: 'hint', style: { padding: '0 4px 12px', lineHeight: '1.6' } },
        '本地数据与这份文件完全一致，正常导入已跳过写入，现有数据没有任何变化。'),
      h('p', { class: 'hint', style: { padding: '0 4px', lineHeight: '1.6' } },
        '重新导入会走完整事务：暂存 → 校验 → 切生效版本，整库重写约 12MB（主包 + 正文包 + 47 个分片）；仅在数据疑似损坏时使用。')),
    submitLabel: '仍然导入',
    onSubmit: () => { setTimeout(onForce, 80); },
  });
}

/* 导入体积护栏（v9.5）：离线包现在 9.5MB，留 13 倍余量；防止误选视频/超大文件把内存打爆。
   解压后再设行数与单行长度上限，挡压缩炸弹（gz 体积小、解开几 GB）。 */
const MAX_IMPORT_BYTES = 128 * 1024 * 1024;
const MAX_IMPORT_LINES = 300000;
/* v9.8：kernel 单行已 ~80MB（financials 57MB + business 20MB），旧上限 64MB 会把整包误判成
   「压缩炸弹」导致离线包导入失败（实测 verify_v95 全灭）。上限改为 100MB（约 1.25× 当前 kernel），
   仍挡明显异常的单行膨胀；主同步路径不经过这里。 */
const MAX_LINE_CHARS = 100 * 1024 * 1024;

function importFile() {
  const inp = h('input', { type: 'file', id: 'fileInput', accept: '.json,.gz,.ndjson,application/json,application/gzip', style: { display: 'none' } });
  inp.addEventListener('change', async () => {
    const f = inp.files[0];
    if (!f) return;
    if (f.size > MAX_IMPORT_BYTES) {
      toast(`文件过大：${(f.size / 1048576).toFixed(1)}MB，上限 ${MAX_IMPORT_BYTES / 1048576}MB`, true);
      inp.value = '';
      return;
    }
    try {
      /* 只按文件头判断是否 gzip，不看扩展名：手机下载后文件名常被改掉 */
      const head = new Uint8Array(await f.slice(0, 2).arrayBuffer());
      const isGz = head[0] === 0x1f && head[1] === 0x8b;
      await doFileImport(f, isGz, false);
    } catch (e) {
      Sync.running = false; syncBarUpdate();
      toast('导入失败：' + (e.message || e), true);
    }
    /* 不复用不了：节点留着（设置页与同步弹层都靠 $('#fileInput') 触发），
       只把 value 清空，这样再次选同一个文件仍会触发 change（第二次即「强制重写」入口）。 */
    inp.value = '';
  });
  document.body.append(inp);
  return inp;
}

/** 文件导入主流程（含幂等守卫；force 只由「仍然导入」确认按钮传进来） */
async function doFileImport(f, isGz, force) {
  const r = await importDataFile(f, isGz, { force });
  if (r.kind === 'skipped') {
    /* 同 hash：一个字节都不写。再选同一个文件 = 明确想重写 → 弹确认，确认后才 force */
    const again = lastSkip.hash && lastSkip.hash === r.hash && (Date.now() - lastSkip.at) < 180000;
    lastSkip = { hash: r.hash, at: Date.now() };
    if (again) confirmForceImport(() => { doFileImport(f, isGz, true).catch(() => { /* 内部已提示 */ }); });
    else toast(`本地已是同一版本（${r.hash}），已跳过写入；再点一次可强制重写`);
    return r;
  }
  if (r.kind === 'ops') {
    if (r.cancelled) return r;
    toast(r.ops ? `已导入 ${r.ops} 条编辑${r.dup ? `（跳过重复 ${r.dup} 条）` : ''}` : '没有新的操作');
    renderSafe();
    return r;
  }
  const extra = r.shards ? ` / ${r.shards} 个板块理由` : '';
  const exc = r.excerpts ? ` / ${r.excerpts} 段资料摘录` : '';
  const rep = r.reports ? ` / ${r.reports} 篇研报` : '';
  toast(`已导入：${r.stocks} 只股票 / ${r.concepts} 个概念${extra}${exc}${rep}`);
  if (r.cacheFailed) toast(`有 ${r.cacheFailed} 个分片未能写入本地缓存，下次打开需重新导入`, true);
  State.settings.lastMasterSyncAt = nowStr();
  State.settings.lastSync = State.settings.lastMasterSyncAt;
  State.settings.lastHash = DB.meta.hash || '';
  await Store.set('settings', State.settings);
  renderSafe();
  preloadShards().catch(() => { /* 后台补分片 */ });
  return r;
}

/* 只放行 http/https：导入数据里可能出现 javascript: / intent: / data:，不能交给系统打开 */
function openUrl(url) {
  const u = String(url || '').trim();
  if (!/^https?:\/\//i.test(u)) { toast('这个链接不是 http/https，已拦截', true); return; }
  if (window.Native && Native.openUrl) Native.openUrl(u);
  else window.open(u, '_blank');
}

/* ------------------------------------------------------------ 视口变化（软键盘不再打死输入框）
   Manifest 是 adjustResize：软键盘弹出/收起会直接改变 window.innerHeight。
   原来 resize 无条件 render()，于是「点输入框 → 得到焦点 → IME 弹出 → 高度变化 → 整页重绘 →
   输入框被新节点替换 → 失焦 → IME 收起 → 高度又变 → 再重绘」，键盘永远弹不出来。
   现在只在「真的需要重排」时重绘：
     · 宽度变化（横竖屏 / 分屏）→ 重绘；
     · 只有高度变化（软键盘、地址栏、手势条抖动）→ 一律跳过，只记录尺寸；
     · 有任何可编辑元素在焦点上 → 无论宽高都不重绘。 */
const viewport = { w: 0, h: 0, wide: null };

function onViewportResize() {
  const w = window.innerWidth || 0;
  const h = window.innerHeight || 0;
  const prevW = viewport.w;
  const prevH = viewport.h;
  viewport.w = w;
  viewport.h = h;
  if (rendering) return;                       /* 重绘过程中触发的 resize 直接忽略（防死循环） */
  const wChanged = prevW !== 0 && w !== prevW;
  const hChanged = prevH !== 0 && h !== prevH;
  if (!wChanged && !hChanged) return;
  if (isEditing()) {
    /* 输入中：只有「宽屏阈值」变了才值得补一次重排，等失焦后由 flushPendingRender 补 */
    if (wChanged && viewport.wide !== null && isWide() !== viewport.wide) pendingRender = true;
    return;
  }
  viewport.wide = isWide();
  if (!wChanged) return;                       /* 只有高度变化：软键盘 / 地址栏 → 不动 DOM */
  render();
}

/* 异步续体（同步/导入/分片预载/清缓存…）里的整页重绘：用户正在输入时先挂起，
   失焦后补一次，避免把正在输入的输入框换走、打断 IME 组词。 */
function renderSafe() {
  if (isEditing()) { pendingRender = true; return; }
  render();
}

function flushPendingRender() {
  if (!pendingRender || isEditing()) return;
  pendingRender = false;
  viewport.wide = isWide();
  render();
}

/* 失焦后补上因输入中被推迟的宽度重排（只在跨过 840px 宽屏阈值时才会挂起） */
document.addEventListener('focusout', () => { setTimeout(flushPendingRender, 180); }, true);

/* 入选理由「展开 / 收起」：行本身是 button，这里用捕获阶段先拦掉，避免误触跳转 */
document.addEventListener('click', (e) => {
  /* 只拦「列表行里那个内联展开」（.basis-inline-toggle），不动股票详情里带 data-basis-toggle 的「理由」面板按钮 */
  const t = e.target && e.target.closest ? e.target.closest('.basis-cell .basis-inline-toggle') : null;
  if (!t) return;
  e.preventDefault();
  e.stopPropagation();
  const b = t.previousElementSibling;
  if (!b) return;
  const clamped = b.classList.toggle('clamp3');
  t.textContent = clamped ? '展开' : '收起';
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter' && e.key !== ' ') return;
  const t = e.target && e.target.closest ? e.target.closest('.basis-cell .basis-inline-toggle') : null;
  if (!t) return;
  e.preventDefault();
  t.click();
}, true);

/* ------------------------------------------------------------ 主题 */
function applyTheme() {
  const t = State.settings.theme;
  if (t === 'auto') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', t);
}
window.__onSystemTheme = () => renderSafe();   /* 系统深浅色切换：编辑中不打断输入 */

/* ------------------------------------------------------------ 迁移引导（v4.1 → v5.1）
   老版本把整个 4.5MB 核心包当 JSON 对象存在 snapshot 键里，分片是 47 个 shard:* 键。
   v5.1 换成 gzip 字节 + kernel/docs 分包，格式不兼容，必须重新同步一次才能用上新的压缩包。
   这里不静默：首次进入弹一条说明，说清「会替换数据、会清掉旧的缓存键、不动你写的东西」。 */
function migrationNotice() {
  sheet({
    title: '存储格式已升级',
    body: h('div', { class: 'form-group' },
      h('p', { class: 'hint', style: { padding: '4px 4px 10px', lineHeight: '1.7' } },
        '新版把数据包拆成「启动必需」与「资料正文」两包，并以压缩字节存进本机：装机占用从 12.8MB 降到 4MB 以内，首屏不再被 47 个分片拖住。'),
      h('p', { class: 'hint', style: { padding: '0 4px 10px', lineHeight: '1.7' } },
        '要完成迁移需要同步一次：会用新格式整包替换本地数据，并清掉旧的快照键与 47 个旧分片缓存键。你在 App 内的编辑、设置与最近搜索都会保留。'),
      h('p', { class: 'hint', style: { padding: '0 4px', lineHeight: '1.7' } },
        '现在不同步也可以继续用，只是仍是旧格式、占用不变；下次点「同步」时会自动完成迁移。')),
    submitLabel: '现在同步',
    hideCancel: false,
    onSubmit: () => { setTimeout(() => startSync(State.settings.syncUrl || DEFAULT_SYNC), 100); },
  });
}

/* ------------------------------------------------------------ 启动 */
async function boot() {
  const t0 = (typeof performance !== 'undefined' ? performance.now() : Date.now());
  await Store.init();
  const st = await Store.get('settings');
  if (st) Object.assign(State.settings, st);
  /* v9.2：离线缓存开关作废——分片一律全量落盘。旧字段 offlineAll 一律按 true 处理并抹掉；
     v8.1 的 idxCollapsed（整块隐藏）改成 idxExpanded（默认只显示两格）。 */
  if ('offlineAll' in State.settings) { delete State.settings.offlineAll; Store.set('settings', State.settings); }
  if ('idxCollapsed' in State.settings) {
    delete State.settings.idxCollapsed;
    if (State.settings.idxExpanded == null) State.settings.idxExpanded = false;
    Store.set('settings', State.settings);
  }
  if (State.settings.idxExpanded == null) State.settings.idxExpanded = false;
  if (State.settings.aboutCollapsed == null) State.settings.aboutCollapsed = true;
  /* 换版后内置同步地址会变：只要用户没手工改过地址，就一律跟当前包的内置地址走。
     v9.9：以前靠 LEGACY_SYNC 白名单，漏加一条就会「装了新包、同步到旧内核」，改为默认跟随 +
     syncUrlCustom 标记（用户在同步弹窗里填了非内置地址才会置位）。 */
  if (State.settings.syncUrl && LEGACY_SYNC.includes(State.settings.syncUrl)) {
    State.settings.syncUrl = DEFAULT_SYNC;
    State.settings.syncUrlCustom = false;
  }
  if (State.settings.syncUrlCustom !== true && State.settings.syncUrl
      && State.settings.syncUrl !== DEFAULT_SYNC && !SYNC_MANIFEST_MIRRORS.includes(State.settings.syncUrl)) {
    State.settings.syncUrl = DEFAULT_SYNC;
  }
  if (!State.settings.syncUrl) State.settings.syncUrl = DEFAULT_SYNC;
  State.recent = (await Store.get('recent')) || [];
  State.recentCids = (await Store.get('recentCids')) || [];
  Changes.ops = (await Store.get('changes')) || [];
  applyTheme();
  /* 启动路径只解 kernel（gzip 152KB → 明文 1.0MB）：股票/概念/索引齐了就能首屏可点。
     v9.14：只认 bundle:active；该版本损坏则退回 bundle:previous 并把指针切回；
     首次从旧版 k7/d7 升级时自动搬进 bundle:<hash>:*（复核第 1 项）。 */
  const bundle = await loadActiveKernel();
  const kernel = bundle.kernel;
  let migrated = false;
  if (kernel) {
    setData(kernel);
    /* 本地编辑回放：kernel 先落地一次（指标/观点/关联等不依赖 docs 的表），
       docs 合并后 mergeDocs 里还会再回放一次，操作幂等所以不会重复。 */
    replayLocalOps();
  } else {
    const legacy = await Store.get('snapshot');
    if (legacy) { setData(legacy); migrated = true; replayLocalOps(); }
    else setData(emptySnap());
  }
  /* 视口基线先记下，之后只在宽度变化时才整页重排（软键盘只改高度，不重绘） */
  viewport.w = window.innerWidth || 0;
  viewport.h = window.innerHeight || 0;
  viewport.wide = isWide();
  window.addEventListener('resize', onViewportResize);
  window.addEventListener('orientationchange', onViewportResize);
  document.body.append(importFile());
  render();
  window.__ready = true;
  window.__bootMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0;
  /* 资料正文（2.4MB raw / 0.85MB gz）挪到空闲时间再解，不参与首屏 */
  const idle = typeof requestIdleCallback === 'function'
    ? (fn) => requestIdleCallback(fn, { timeout: 1500 })
    : (fn) => setTimeout(fn, 200);
  idle(() => {
    if (bundle.rolledBack) toast('当前数据版本损坏，已自动回退到上一版本', true);
    loadDocs()
      .then(() => purgeStale({ noRender: true }))      /* 启动扫一次：过期资料直接剔除 */
      .catch(() => { /* 离线时静默，资料页显示空态 */ });
  });
  /* 回到前台再扫一次：手机放一晚再打开，过期资料不该还挂在时间线上 */
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') purgeStale().catch(() => { /* ignore */ });
  });
  /* 只预热最近打开的 3 个概念分片，其余点开再下 */
  setTimeout(() => { preloadShards().catch(() => {}); }, 600);
  if (migrated && !State.settings.v7Notice) {
    State.settings.v7Notice = true;
    Store.set('settings', State.settings);
    setTimeout(() => { try { migrationNotice(); } catch (e) { /* ignore */ } }, 400);
  }
  window.__back = () => {
    if ($('#sheetHost').children.length) { $('#sheetHost').lastChild.classList.remove('show'); setTimeout(() => $('#sheetHost').lastChild?.remove(), 200); return true; }
    if (State.stack.length) { pop(); return true; }
    if (State.tab !== 'concepts') { go('concepts'); return true; }
    return false;
  };
}
boot();
