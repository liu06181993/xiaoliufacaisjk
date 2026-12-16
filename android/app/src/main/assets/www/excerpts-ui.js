/* ============================================================
 * excerpts-ui.js — 「资料原文摘录」展示层模块（经典脚本，无构建步骤）
 *
 *  - 数据来自全局 EXC（excerpts-data.js，另一工作包提供），调用前做存在性保护。
 *  - app.js 全局量（h / append / esc / icon / I / row / group / emptyState /
 *    sheet / push / pop / getStock / getConcept / getNote / stockName /
 *    conceptName / fullDate / shortDate / dateTime / openUrl / toast / hl /
 *    num）只在函数体内引用，模块顶层不求值。
 *  - 摘录与实体的关系统一表述为「资料提及」，仅表示资料中提到该股票/概念，
 *    不代表业务关联；不使用任何业务关系类徽章或行组件。
 * ============================================================ */

const EXCUI = (function () {
  /* 已知 kind 的中文映射；数据侧未固定枚举，未知值原样显示（过长截断）。 */
  const KIND_LABEL = {
    summary: '摘要',
    quote: '引文',
    mention: '提及',
    data: '数据',
    opinion: '观点',
    event: '事件',
  };

  const DEFAULT_LIMIT = 20;

  /* 展开状态跨重绘保留：key 为 note:<nid> / stock:<code> / concept:<cid>。 */
  const expanded = new Map();

  /* ---------------------------------------------------------- 工具 */

  function exc() {
    return typeof EXC !== 'undefined' && EXC && typeof EXC === 'object' ? EXC : null;
  }

  /* 安全调用全局函数：缺失 / 抛异常时返回 null，不影响页面渲染。 */
  function safeCall(fn, ...args) {
    if (typeof fn !== 'function') return null;
    try { return fn(...args); } catch (e) { return null; }
  }

  function arr(v) { return Array.isArray(v) ? v : []; }

  function kindLabel(k) {
    if (k == null) return null;
    const s = String(k).trim();
    if (!s) return null;
    if (KIND_LABEL[s]) return KIND_LABEL[s];
    return s.length > 12 ? s.slice(0, 12) + '…' : s;
  }

  /* 列表里的位置标签：优先用段号（seq 是入库时的段落序号，稳定可信）。
     数据侧 char_start / char_end 偶有 2–3 字偏移，列表里不给字符区间，免得误导。 */
  function posLabel(x) {
    if (!x) return null;
    const seq = x.seq;
    if (typeof seq === 'number' && Number.isFinite(seq)) return `第 ${seq} 段`;
    if (typeof seq === 'string' && seq.trim() !== '' && Number.isFinite(Number(seq))) return `第 ${Number(seq)} 段`;
    return null;
  }

  /* 在资料正文里按原文重新定位摘录：indexOf 命中即精确；找不到再回落 char_start（标「近似」）。
     数据侧偏移修正后这里反而会命中 exact，无需再改。 */
  function locateExcerpt(x) {
    if (!x) return null;
    const text = cleanText(x);
    const note = noteOf(x);
    const content = note && note.content != null ? String(note.content) : '';
    if (text && content) {
      const at = content.indexOf(text);
      if (at >= 0) return { start: at, end: at + text.length, exact: true };
    }
    const a = x.char_start;
    const b = x.char_end;
    if (typeof a === 'number' && Number.isFinite(a)) {
      const end = (typeof b === 'number' && Number.isFinite(b)) ? b : a + (text ? text.length : 0);
      return { start: a, end, exact: false };
    }
    return null;
  }

  function cleanText(x) {
    if (!x || x.text == null) return '';
    const s = String(x.text);
    return s.trim() === '' ? '' : s;
  }

  function noteOf(x) {
    if (!x || x.nid == null) return null;
    return safeCall(typeof getNote === 'function' ? getNote : null, x.nid) || null;
  }

  function noteTitle(note) {
    if (note && note.title != null && String(note.title).trim() !== '') return String(note.title);
    return '（未命名资料）';
  }

  function noteDate(note) {
    if (!note || note.date == null) return '';
    const d = safeCall(typeof fullDate === 'function' ? fullDate : null, note.date);
    return d && d !== '—' ? String(d) : '';
  }

  function codesOf(x) {
    const e = exc();
    if (!x) return [];
    return arr(e && safeCall(e.codesOf, x.id));
  }

  function cidsOf(x) {
    const e = exc();
    if (!x) return [];
    return arr(e && safeCall(e.cidsOf, x.id));
  }

  function stockLabel(code) {
    const nm = safeCall(typeof stockName === 'function' ? stockName : null, code);
    return nm && String(nm).trim() !== '' ? String(nm) : String(code);
  }

  function conceptLabel(cid) {
    const nm = safeCall(typeof conceptName === 'function' ? conceptName : null, cid);
    return nm && nm !== '—' && String(nm).trim() !== '' ? String(nm) : `概念 ${String(cid)}`;
  }

  /* ---------------------------------------------------------- 聚焦与高亮
     实体页（股票/概念）里，一条摘录往往提到多只股票，用户只想看「关于当前这只」的那段话。
     做法：以当前实体名为中心截取窗口，并把所有出现位置高亮；不改动原文，只做显示层裁剪。 */
  const FOCUS_BEFORE = 70;
  const FOCUS_AFTER = 110;
  const FOCUS_MAX = 200;

  /* 数据里的股票/概念名带排版空格与全角字母（`万  科Ａ`、`深 赛 格`、`中国AI 50`），
     而正文写的是规整写法（`万科A`）。字面匹配永远落空 → 摘录列出来了却不高亮、不聚焦。
     名称一律先展开成等价写法再匹配：原名 / 去空白 / 半角 / 去空白+半角。 */
  function toHalfWidth(v) {
    let s = String(v == null ? '' : v);
    try { s = s.normalize('NFKC'); } catch (err) { /* 老内核无 normalize，走下面的逐字符映射 */ }
    return s
      .replace(/[\uFF01-\uFF5E]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
      .replace(/\u3000/g, ' ');
  }

  /** 一个名称的等价写法（原名排第一，显示层优先用它） */
  function nameVariants(v) {
    const raw = String(v == null ? '' : v).trim();
    if (!raw) return [];
    const noSpace = raw.replace(/[\s\u00A0\u3000]+/g, '');
    const out = [];
    for (const t of [raw, noSpace, toHalfWidth(raw), toHalfWidth(noSpace)]) {
      if (t && !out.includes(t)) out.push(t);
    }
    return out;
  }

  /** 收集要高亮的关键词：当前实体名（含等价写法）优先，其次代码，最后概念名。
      顺序即优先级 —— 名称的命中位置比代码里的数字更值得作为聚焦中心。 */
  function focusTerms(opts) {
    const out = [];
    const add = (v) => {
      nameVariants(v).forEach((t) => { if (t.length >= 2 && !out.includes(t)) out.push(t); });
    };
    if (opts && opts.focusName) add(opts.focusName);
    if (opts && opts.focusCid != null && typeof conceptName === 'function') {
      add(safeCall(conceptName, opts.focusCid));
    }
    if (opts && opts.focusCode) {
      add(opts.focusCode);
      add(String(opts.focusCode).split('.')[0]);
    }
    return out;
  }

  /** 依次尝试各候选词，返回首个命中（{ term, index }）；都不命中返回 null */
  function firstHitTerm(text, terms) {
    for (const t of terms) {
      const i = text.indexOf(t);
      if (i >= 0) return { term: t, index: i };
    }
    return null;
  }

  /** 关键词首次出现位置；没有则 -1 */
  function firstHit(text, terms) {
    const hit = firstHitTerm(text, terms);
    return hit ? hit.index : -1;
  }

  /** 弹层提示里显示的实体名：优先正文里实际命中的那种写法（`万科A`），别把 `万  科Ａ` 抛给用户 */
  function focusDisplay(opts, text, terms) {
    const hit = text ? firstHitTerm(text, terms) : null;
    if (hit) return hit.term;
    if (opts && opts.focusName) return String(opts.focusName).trim();
    if (opts && opts.focusCid != null && typeof conceptName === 'function') {
      const nm = safeCall(conceptName, opts.focusCid);
      if (nm && nm !== '—') return String(nm);
    }
    if (opts && opts.focusCode) return String(opts.focusCode);
    return terms && terms[0] ? terms[0] : '';
  }

  /** 以首个命中位置为中心截取窗口；返回 { text, cutHead, cutTail } */
  function focusWindow(text, terms) {
    if (!text) return { text: '', cutHead: false, cutTail: false };
    if (text.length <= FOCUS_MAX) return { text, cutHead: false, cutTail: false };
    const hit = firstHit(text, terms);
    let start = hit < 0 ? 0 : Math.max(0, hit - FOCUS_BEFORE);
    let end = Math.min(text.length, start + FOCUS_MAX);
    if (hit >= 0) end = Math.min(text.length, Math.max(end, hit + FOCUS_AFTER));
    if (end - start < FOCUS_MAX) start = Math.max(0, end - FOCUS_MAX);
    return { text: text.slice(start, end), cutHead: start > 0, cutTail: end < text.length };
  }

  /** 把文本按关键词切成节点，命中部分用 <mark> 高亮（纯 DOM 构造，不拼 HTML） */
  function highlight(text, terms) {
    const frag = document.createDocumentFragment();
    if (!text) return frag;
    if (!terms || !terms.length) { frag.append(text); return frag; }
    const marks = [];
    for (const t of terms) {
      if (!t) continue;
      let i = text.indexOf(t);
      while (i >= 0) {
        marks.push([i, i + t.length, t.length]);
        i = text.indexOf(t, i + t.length);
      }
    }
    if (!marks.length) { frag.append(text); return frag; }
    /* 先长词后短词：长词优先占位，与已保留区间重叠的短词直接丢弃，
       避免 `万科`/`A` 这类短词把 `万科A`、`中国AI 50` 切碎 */
    marks.sort((a, b) => (b[2] - a[2]) || (a[0] - b[0]));
    const keep = [];
    for (const [a, b] of marks) {
      if (keep.some(([x, y]) => a < y && x < b)) continue;
      keep.push([a, b]);
    }
    keep.sort((a, b) => a[0] - b[0]);
    let pos = 0;
    for (const [a, b] of keep) {
      if (a > pos) frag.append(text.slice(pos, a));
      frag.append(h('mark', { class: 'exc-hl' }, text.slice(a, b)));
      pos = b;
    }
    if (pos < text.length) frag.append(text.slice(pos));
    return frag;
  }

  /* ---------------------------------------------------------- 提及 chip
     实体页常见一条摘录提到十几二十只股票，全铺出来会把「关于这只的那段话」淹掉：
     当前实体永远排第一并单独描边，其余收进「另提及 N 只」，点一下就地展开；
     资料详情页（note）保持全部显示，不收敛。 */
  const CHIP_COLLAPSE_FROM = 2;   /* 其它提及 ≥2 个才收起，只多一个就直接显示 */

  function mentionChips(x, opts) {
    const codes = codesOf(x);
    const cids = cidsOf(x);
    if (!codes.length && !cids.length) return null;

    const entityCtx = !!(opts && opts.context === 'entity');
    const fCode = entityCtx && opts.focusCode != null ? String(opts.focusCode) : null;
    const fCid = entityCtx && opts.focusCid != null ? String(opts.focusCid) : null;

    const all = [];
    codes.forEach((code) => {
      all.push({ kind: 'stock', key: String(code), label: stockLabel(code), code: String(code) });
    });
    cids.forEach((cid) => {
      all.push({ kind: 'concept', key: String(cid), label: conceptLabel(cid), cid: String(cid) });
    });

    const chipOf = (it, current) => {
      const attrs = {
        class: current ? 'exc-chip exc-chip-current' : 'exc-chip',
        'data-exc': 'mention-chip',
        'data-kind': it.kind,
      };
      if (it.kind === 'stock') attrs['data-code'] = it.code;
      else attrs['data-cid'] = it.cid;
      if (current) attrs['data-current'] = '1';
      attrs.onClick = (e) => {
        if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
        if (it.kind === 'stock') push({ type: 'stock', code: it.code });
        else push({ type: 'concept', id: Number(it.cid) });
      };
      return it.kind === 'stock'
        ? h('button', attrs, it.label, h('span', { class: 'exc-chip-code' }, it.code))
        : h('button', attrs, it.label);
    };

    let current = null;
    if (entityCtx) {
      current = all.find((it) => (it.kind === 'stock' ? fCode != null && it.code === fCode
        : fCid != null && it.cid === fCid)) || null;
    }
    const others = all.filter((it) => it !== current);

    const wrap = h('div', { class: 'exc-chips' },
      h('span', { class: 'exc-chips-label' }, '资料提及'));
    if (current) wrap.append(chipOf(current, true));

    /* 资料详情页：全部列出；实体页：≤1 个其它提及直接列出，更多则收起 */
    if (!entityCtx || others.length <= 1) {
      others.forEach((it) => wrap.append(chipOf(it, false)));
      if (entityCtx && current && !others.length) {
        wrap.append(h('span', { class: 'exc-chips-note' }, '仅提到当前这一项'));
      }
      return wrap;
    }

    const key = `chips:${fCode != null ? 'stock:' + fCode : 'concept:' + fCid}`;
    const rest = h('span', { class: 'exc-chips-rest' });
    const nS = others.filter((o) => o.kind === 'stock').length;
    const nC = others.length - nS;
    const moreLabel = nC
      ? (nS ? `另提及 ${nS} 只 / ${nC} 个概念` : `另提及 ${nC} 个概念`)
      : `另提及 ${nS} 只`;

    const paint = () => {
      rest.innerHTML = '';
      const open = expanded.get(key) === true;
      if (open) others.forEach((it) => rest.append(chipOf(it, false)));
      rest.append(h('button', {
        class: `exc-chip-more ${open ? 'on' : ''}`,
        'data-exc': 'chips-more',
        'aria-expanded': open ? 'true' : 'false',
        onClick: (e) => {
          if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
          if (expanded.get(key) === true) expanded.delete(key); else expanded.set(key, true);
          paint();
        },
      }, open ? '收起提及' : moreLabel, h('span', { class: 'ico exc-chip-chev', html: (typeof I !== 'undefined' && I && I.chev) || '' })));
    };
    paint();
    wrap.append(rest);

    /* 收起且超出 2 个时仍给一个总览数字，方便判断要不要展开 */
    return wrap;
  }

  /* ---------------------------------------------------------- 摘录行 */

  function buildMeta(x, noteMeta) {
    const meta = h('div', { class: 'exc-meta' });
    const kl = kindLabel(x.kind);
    if (kl) meta.append(h('span', { class: 'exc-kind' }, kl));
    const pos = posLabel(x);
    if (pos) meta.append(h('span', { class: 'exc-pos' }, pos));
    if (noteMeta) meta.append(h('span', { class: 'exc-note' }, noteMeta));
    const cover = coverOf(x);
    if (cover) {
      /* 中性提示：这段摘录所属资料已被更新的汇总覆盖，点一下去新资料看新口径。
         没有冲突的摘录不加任何标记。 */
      meta.append(h('button', {
        class: 'exc-cover',
        'data-exc': 'cover',
        'data-cover-nid': String(cover.nid),
        onClick: (e) => {
          if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
          try { if (typeof closeAllSheets === 'function') closeAllSheets(); } catch (err) { /* 忽略 */ }
          push({ type: 'note', id: cover.nid });
        },
      }, `已由 ${cover.label}更新`));
    }
    return meta;
  }

  /* 该摘录是否被新资料覆盖过（app.js 的 conflictCover 提供，缺失时视为无） */
  function coverOf(x) {
    if (!x) return null;
    const fn = typeof conflictCover === 'function' ? conflictCover : null;
    return safeCall(fn, x.nid == null ? null : x.nid, x.id == null ? null : x.id) || null;
  }

  function excerptRow(x, opts) {
    opts = opts || {};
    const context = opts.context === 'entity' ? 'entity' : 'note';
    const xid = x && x.id != null ? String(x.id) : '';
    const terms = focusTerms(opts);

    const main = h('div', { class: 'exc-row-main' });
    main.append(buildMeta(x, opts.noteMeta || null));

    const text = cleanText(x);
    const body = h('div', { class: 'exc-text' });
    if (!text) {
      body.append('（该摘录无正文）');
    } else if (terms.length) {
      /* 实体页：只显示围绕当前实体的那一段，并高亮；原文一字不改 */
      const win = focusWindow(text, terms);
      if (win.cutHead) body.append(h('span', { class: 'exc-cut' }, '…'));
      body.append(highlight(win.text, terms));
      if (win.cutTail) body.append(h('span', { class: 'exc-cut' }, '…'));
      if (win.cutHead || win.cutTail) {
        body.append(h('div', { class: 'exc-cutnote' }, `已截取与当前${opts.focusKind === 'concept' ? '概念' : '股票'}相关的片段，点「看整段」查看完整原文`));
      }
    } else {
      body.append(text);
    }
    main.append(body);

    const chips = mentionChips(x, { context, focusCode: opts.focusCode, focusCid: opts.focusCid });
    if (chips) main.append(chips);

    if (context === 'entity') {
      /* 实体区块：默认就在本页看整段（高亮当前实体），不再把人甩到资料原文里自己找 */
      main.append(h('button', {
        class: 'exc-full',
        'data-exc': 'open-full',
        onClick: (e) => {
          if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
          EXCUI.excerptSheet(xid, { focusName: opts.focusName, focusCode: opts.focusCode, focusCid: opts.focusCid, focusKind: opts.focusKind });
        },
      }, '看整段'));
    }

    const rowEl = h('div', {
      class: 'exc-row',
      'data-exc': 'excerpt-row',
      'data-xid': xid,
    }, main);

    main.addEventListener('click', () => {
      /* 两种上下文都打开整段弹层；资料原文改为弹层里的次要入口 */
      EXCUI.excerptSheet(xid, {
        focusName: opts.focusName, focusCode: opts.focusCode,
        focusCid: opts.focusCid, focusKind: opts.focusKind,
      });
    });

    return rowEl;
  }

  function buildRow(x, context, focus) {
    const opts = { context };
    if (context === 'entity') {
      const note = noteOf(x);
      const t = noteTitle(note);
      const d = noteDate(note);
      opts.noteMeta = d ? `${t} · ${d}` : t;
    }
    if (focus) Object.assign(opts, focus);
    return excerptRow(x, opts);
  }

  /* ---------------------------------------------------------- 区块骨架 */

  function banner() {
    return h('div', { class: 'exc-banner' },
      h('span', { class: 'exc-banner-ico', html: (typeof I !== 'undefined' && I && I.info) || '' }),
      h('div', { class: 'exc-banner-body' },
        h('div', { class: 'exc-banner-title' }, '资料原文摘录'),
        h('p', { class: 'exc-banner-desc' },
          '以下为资料原文摘录，仅表示资料中提到该股票/概念，不代表业务关联。')));
  }

  function buildSection(cfg) {
    const rows = arr(cfg.rows);
    const limit = cfg.limit || DEFAULT_LIMIT;
    const stateKey = cfg.stateKey;
    const isExpanded = () => stateKey != null && expanded.get(stateKey) === true;

    const root = h('div', { class: 'exc-section', data: cfg.rootAttrs });
    root.append(banner());
    root.append(h('div', { class: 'exc-group-head' }, `资料原文摘录 · ${rows.length}`));

    const host = h('div', { class: 'exc-list' });

    /* 先按 limit 切片再构造 DOM，避免全量逐条建节点后丢弃。 */
    const paint = () => {
      host.innerHTML = '';
      const list = isExpanded() ? rows : rows.slice(0, limit);
      list.forEach((x) => host.append(buildRow(x, cfg.context, cfg.focus)));
      if (!isExpanded() && rows.length > limit) {
        host.append(h('button', {
          class: 'exc-more',
          'data-exc': 'expand',
          onClick: () => {
            if (stateKey != null) expanded.set(stateKey, true);
            paint();
          },
        }, `还有 ${rows.length - limit} 条，展开全部`));
      }
    };
    paint();
    root.append(host);
    return root;
  }

  /* ---------------------------------------------------------- 对外接口 */

  function noteSection(nid, opts) {
    opts = opts || {};
    const e = exc();
    if (!e || typeof e.ofNote !== 'function') return null;
    let rows = [];
    try { rows = arr(e.ofNote(nid)); } catch (err) { rows = []; }
    if (!rows.length) return null;
    return buildSection({
      rootAttrs: { exc: 'note-section', nid: String(nid) },
      rows,
      context: 'note',
      limit: opts.limit,
      stateKey: `note:${String(nid)}`,
    });
  }

  function entitySection(opts) {
    opts = opts || {};
    const { code, cid, limit } = opts;
    const e = exc();
    if (!e) return null;

    let rows = [];
    try {
      if (code != null) rows = typeof e.ofCode === 'function' ? arr(e.ofCode(code)) : [];
      else if (cid != null) rows = typeof e.ofCid === 'function' ? arr(e.ofCid(cid)) : [];
    } catch (err) { rows = []; }
    if (!rows.length) return null;

    const rootAttrs = code != null
      ? { exc: 'entity-section', code: String(code) }
      : { exc: 'entity-section', cid: String(cid) };
    const stateKey = code != null ? `stock:${String(code)}` : `concept:${String(cid)}`;

    /* 实体页：把当前实体名传下去，摘录只显示与它相关的那一段并高亮 */
    let focus = null;
    if (code != null) {
      focus = {
        focusCode: String(code),
        focusName: typeof stockName === 'function' ? safeCall(stockName, code) : null,
        focusKind: 'stock',
      };
    } else if (cid != null) {
      focus = { focusCid: cid, focusKind: 'concept' };
    }

    return buildSection({
      rootAttrs,
      rows,
      context: 'entity',
      limit,
      stateKey,
      focus,
    });
  }

  function excerptSheet(xid, focusOpts) {
    const e = exc();
    let x = null;
    if (e && typeof e.get === 'function') {
      try { x = e.get(xid); } catch (err) { x = null; }
    }
    if (!x) {
      safeCall(typeof toast === 'function' ? toast : null, '未找到该摘录');
      return;
    }

    const sheetXid = x.id != null ? String(x.id) : String(xid);
    const body = h('div', {
      class: 'exc-sheet',
      'data-exc': 'excerpt-sheet',
      'data-xid': sheetXid,
    });

    const meta = h('div', { class: 'exc-meta' });
    let metaCount = 0;
    const kl = kindLabel(x.kind);
    if (kl) { meta.append(h('span', { class: 'exc-kind' }, kl)); metaCount += 1; }
    const pos = posLabel(x);
    if (pos) { meta.append(h('span', { class: 'exc-pos' }, pos)); metaCount += 1; }
    /* 字符位置按原文重新核对过才显示；只回落到 char_start 时标「近似」，不冒充精确 */
    const loc = locateExcerpt(x);
    if (loc && loc.exact) {
      meta.append(h('span', { class: 'exc-pos', 'data-exc': 'pos-exact' }, `原文命中 ${loc.start}–${loc.end}`));
      metaCount += 1;
    } else if (loc) {
      meta.append(h('span', { class: 'exc-pos', 'data-exc': 'pos-approx' }, `原文位置约 ${loc.start}–${loc.end}`));
      metaCount += 1;
    }
    if (metaCount > 0) body.append(meta);

    const text = cleanText(x);
    const terms = focusTerms(focusOpts || {});
    const textBox = h('div', { class: 'exc-sheet-text' });
    if (!text) {
      textBox.append('（该摘录无正文）');
    } else {
      textBox.append(highlight(text, terms));
    }
    body.append(textBox);
    if (terms.length) {
      const label = focusDisplay(focusOpts || {}, text, terms);
      body.append(h('div', { class: 'exc-sheet-hint' },
        `已高亮本段中与「${label}」相关的表述`));
    }

    const chips = mentionChips(x, {
      context: (focusOpts && (focusOpts.focusCode != null || focusOpts.focusCid != null)) ? 'entity' : 'note',
      focusCode: focusOpts && focusOpts.focusCode,
      focusCid: focusOpts && focusOpts.focusCid,
    });
    if (chips) body.append(chips);

    if (x.nid != null) {
      const note = noteOf(x);
      body.append(h('div', { class: 'exc-sheet-sub' }, '本段出处'));
      body.append(h('button', {
        class: 'exc-sheet-note',
        'data-exc': 'goto-note',
        onClick: () => {
          /* 带上摘录在原文里的位置，资料详情打开后直接滚到那一段并高亮 */
          const at = loc && typeof loc.start === 'number'
            ? { start: loc.start, len: Math.max(1, (loc.end || loc.start) - loc.start) }
            : null;
          /* 先关掉弹层再跳，否则新详情被遮罩压住，用户会以为没反应 */
          try { if (typeof closeAllSheets === 'function') closeAllSheets(); } catch (e) { /* 忽略 */ }
          push(at ? { type: 'note', id: x.nid, excAt: at } : { type: 'note', id: x.nid });
        },
      }, h('span', { class: 'exc-grow' }, h('span', { class: 'exc-sheet-note-title' }, noteTitle(note))),
        h('span', { class: 'exc-sheet-chev', html: (typeof I !== 'undefined' && I && I.chev) || '' })));
    }

    /* 打开后自动滚到第一处高亮，省得自己找 */
    const scrollToHit = () => {
      const mark = textBox.querySelector('mark.exc-hl');
      if (mark && typeof mark.scrollIntoView === 'function') {
        try { mark.scrollIntoView({ block: 'center', behavior: 'auto' }); } catch (e) { /* ignore */ }
      }
    };
    setTimeout(scrollToHit, 60);

    safeCall(typeof sheet === 'function' ? sheet : null, {
      title: '资料原文摘录',
      body,
      plain: true,
      submitLabel: '关闭',
      hideCancel: true,
    });
  }

  return {
    noteSection,
    entitySection,
    excerptSheet,
    excerptRow,
  };
})();
