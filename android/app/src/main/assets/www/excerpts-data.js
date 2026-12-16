/* =====================================================================
   「资料原文摘录」数据层模块
   经典脚本（非 ES module），挂载全局对象 EXC。
   说明：本文件顶层不读取 app.js 侧的任何运行时全局量，也不依赖 DOM /
   浏览器宿主对象；外部状态仅在函数体内按需访问，模块可在 Node 中直接
   eval 运行。
   ===================================================================== */

/* ------------------------------------------------------------ 工具 */

/* 是否为可解析的数字（兼容 number 与数字字符串；空串/null/undefined 视为非法） */
function excIsNum(v) {
  if (v === null || v === undefined) return false;
  if (typeof v === 'number') return Number.isFinite(v);
  if (typeof v === 'string') {
    const t = v.trim();
    return t !== '' && Number.isFinite(Number(t));
  }
  return false;
}

/* 数字取值：非法时返回 null */
function excNum(v) {
  return excIsNum(v) ? Number(v) : null;
}

/* nid / cid 比较键：字符串化后比较，兼容数字与字符串两种输入 */
function excIdKey(v) {
  return v === null || v === undefined ? '' : String(v);
}

/* 字符位置：仅有限数字保留，其余（null / 字符串 / NaN / 对象）置 null */
function excPos(v) {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

/* 摘录 id 比较（字符串键，稳定排序兜底） */
function excIdCmp(a, b) {
  const ka = String(a.id);
  const kb = String(b.id);
  return ka < kb ? -1 : ka > kb ? 1 : 0;
}

/* seq 升序：数字在前按数值升序，缺失/非法 seq 排末尾；并列再按 id 升序 */
function excSeqCmp(a, b) {
  const sa = excNum(a.seq);
  const sb = excNum(b.seq);
  if (sa === null && sb === null) return excIdCmp(a, b);
  if (sa === null) return 1;
  if (sb === null) return -1;
  if (sa !== sb) return sa - sb;
  return excIdCmp(a, b);
}

/* ------------------------------------------------------------ 内部状态 */

const EXC = (function () {
  /* String(id) -> record
     record: { id, nid, nidKey, seq, text, char_start, char_end, kind,
               date, codes: [], cids: [] } */
  let byId = new Map();
  let byNote = new Map();    /* nidKey -> [xid] */
  let byCode = new Map();    /* code   -> [xid] */
  let byCid = new Map();     /* cidKey -> [xid] */
  let noteDates = new Map(); /* nidKey -> date string */
  let dropped = 0;

  /* 清空全部内存状态 */
  function clear() {
    byId = new Map();
    byNote = new Map();
    byCode = new Map();
    byCid = new Map();
    noteDates = new Map();
    dropped = 0;
  }

  /* 统计：mentions 为去重后的有效提及条数 */
  function recomputeStats() {
    let stocks = 0;
    let concepts = 0;
    for (const r of byId.values()) {
      stocks += r.codes.length;
      concepts += r.cids.length;
    }
    return {
      excerpts: byId.size,
      stock_mentions: stocks,
      concept_mentions: concepts,
      dropped: dropped,
    };
  }

  /* 规范化并登记一条摘录；非法记录计入 dropped */
  function addExcerpt(x) {
    if (!x || typeof x !== 'object') { dropped++; return; }
    if (!excIsNum(x.nid)) { dropped++; return; }

    const nidRaw = x.nid;
    const nidKey = excIdKey(nidRaw);
    const seqRaw = x.seq === undefined ? null : x.seq;

    /* id 缺失兜底：x_${nid}_${seq}（仅作内部键与对外 id） */
    let idRaw;
    if (x.id === null || x.id === undefined || x.id === '') {
      idRaw = 'x_' + excIdKey(nidRaw) + '_' + excIdKey(seqRaw);
    } else {
      idRaw = x.id;
    }
    const idKey = String(idRaw);
    if (byId.has(idKey)) return; /* 重复 id 静默保留首条，不计脏数据 */

    const record = {
      id: idRaw,
      nid: nidRaw,
      nidKey: nidKey,
      seq: seqRaw,
      text: x.text === undefined ? null : x.text, /* 原样保留，不 trim 内部换行 */
      char_start: excPos(x.char_start),
      char_end: excPos(x.char_end),
      kind: x.kind === undefined ? null : x.kind, /* 未知枚举原样保留 */
      date: noteDates.get(nidKey) || '',
      codes: [],
      cids: [],
    };
    byId.set(idKey, record);

    if (!byNote.has(nidKey)) byNote.set(nidKey, []);
    byNote.get(nidKey).push(idKey);
  }

  /* 在实体索引数组里登记一个 xid（去重） */
  function pushIndex(map, key, idKey) {
    if (!map.has(key)) map.set(key, []);
    const arr = map.get(key);
    if (!arr.includes(idKey)) arr.push(idKey);
  }

  /* 登记股票/概念提及；非法行计入 dropped */
  function addMention(kind, row) {
    if (!row || typeof row !== 'object') { dropped++; return; }
    const rec = row.xid === null || row.xid === undefined
      ? null : byId.get(String(row.xid));
    if (!rec) { dropped++; return; } /* 孤立 xid 引用 */

    if (kind === 'stock') {
      const code = row.code === null || row.code === undefined
        ? '' : String(row.code).trim(); /* 不改大小写、不补市场后缀 */
      if (!code) { dropped++; return; }
      if (rec.codes.includes(code)) return; /* 同一 (xid, code) 去重 */
      rec.codes.push(code);
      pushIndex(byCode, code, String(rec.id));
    } else {
      const cidEmpty = row.cid === null || row.cid === undefined ||
        String(row.cid).trim() === '';
      if (cidEmpty) { dropped++; return; }
      const cidKey = excIdKey(row.cid).trim();
      if (rec.cids.some((c) => excIdKey(c) === cidKey)) return; /* 去重 */
      rec.cids.push(row.cid);
      pushIndex(byCid, cidKey, String(rec.id));
    }
  }

  /* 从所有实体索引中摘除某个 xid */
  function detachIndex(idKey) {
    for (const map of [byCode, byCid]) {
      for (const [key, arr] of map) {
        const i = arr.indexOf(idKey);
        if (i >= 0) {
          arr.splice(i, 1);
          if (arr.length === 0) map.delete(key);
        }
      }
    }
  }

  /* 公开对象视图（浅拷贝，避免外部改动内部状态） */
  function publicView(rec) {
    return {
      id: rec.id,
      nid: rec.nid,
      seq: rec.seq,
      text: rec.text,
      char_start: rec.char_start,
      char_end: rec.char_end,
      kind: rec.kind,
    };
  }

  /* 实体维度排序：资料日期倒序 → nid 倒序 → seq 升序（再 id 升序兜底） */
  function cmpEntity(a, b) {
    const da = a.date || '';
    const db = b.date || '';
    if (da !== db) return da < db ? 1 : -1;
    const na = excNum(a.nid);
    const nb = excNum(b.nid);
    if (na !== null && nb !== null && na !== nb) return nb - na;
    const ka = excIdKey(a.nid);
    const kb = excIdKey(b.nid);
    if (ka !== kb) return ka < kb ? 1 : -1;
    return excSeqCmp(a, b);
  }

  /* ------------------------- 对外接口 ------------------------- */

  /* 从快照读取三个数组 + snap.notes（用于按资料日期排序），重建索引。
     幂等；snap 为 null/缺字段/脏数据时不抛异常。 */
  function load(snap) {
    clear();
    if (!snap || typeof snap !== 'object') return;

    const notes = Array.isArray(snap.notes) ? snap.notes : [];
    for (const n of notes) {
      if (n && excIsNum(n.id)) {
        noteDates.set(excIdKey(n.id), n.date == null ? '' : String(n.date));
      }
    }

    const excerpts = Array.isArray(snap.excerpts) ? snap.excerpts : [];
    for (const x of excerpts) addExcerpt(x);

    const stocks = Array.isArray(snap.excerpt_stocks) ? snap.excerpt_stocks : [];
    for (const row of stocks) addMention('stock', row);

    const concepts = Array.isArray(snap.excerpt_concepts) ? snap.excerpt_concepts : [];
    for (const row of concepts) addMention('concept', row);
  }

  /* 摘录条数 */
  function size() {
    return byId.size;
  }

  /* 统计信息 */
  function stats() {
    return recomputeStats();
  }

  /* 单条摘录（规范化对象）或 null */
  function get(xid) {
    if (xid === null || xid === undefined) return null;
    const rec = byId.get(String(xid));
    return rec ? publicView(rec) : null;
  }

  /* 某篇资料的全部摘录：seq 升序（缺失/相同再按 id 升序） */
  function ofNote(nid) {
    const nidKey = excIdKey(nid);
    const xids = byNote.get(nidKey) || [];
    return xids
      .map((k) => byId.get(k))
      .filter(Boolean)
      .sort(excSeqCmp)
      .map(publicView);
  }

  /* 提及该股票的全部摘录：日期倒序 → nid 倒序 → seq 升序 */
  function ofCode(code) {
    const key = code === null || code === undefined ? '' : String(code).trim();
    const xids = byCode.get(key) || [];
    return xids
      .map((k) => byId.get(k))
      .filter(Boolean)
      .sort(cmpEntity)
      .map(publicView);
  }

  /* 提及该概念的全部摘录：同上 */
  function ofCid(cid) {
    const cidKey = excIdKey(cid).trim();
    const xids = byCid.get(cidKey) || [];
    return xids
      .map((k) => byId.get(k))
      .filter(Boolean)
      .sort(cmpEntity)
      .map(publicView);
  }

  /* 该摘录提及的股票代码数组（去重、顺序稳定） */
  function codesOf(xid) {
    const rec = xid === null || xid === undefined ? null : byId.get(String(xid));
    return rec ? [...rec.codes] : [];
  }

  /* 该摘录提及的概念 id 数组（去重、顺序稳定） */
  function cidsOf(xid) {
    const rec = xid === null || xid === undefined ? null : byId.get(String(xid));
    return rec ? [...rec.cids] : [];
  }

  /* 本地删除资料时级联清理其摘录与提及关系 */
  function dropNote(nid) {
    const nidKey = excIdKey(nid);
    const xids = byNote.get(nidKey) || [];
    for (const idKey of xids) {
      detachIndex(idKey);
      byId.delete(idKey);
    }
    byNote.delete(nidKey);
  }

  /* 导出快照，供 serialize() 合并进备份 */
  function toSnapshot() {
    const excerpts = [];
    const excerpt_stocks = [];
    const excerpt_concepts = [];
    for (const rec of byId.values()) {
      excerpts.push({
        id: rec.id,
        nid: rec.nid,
        seq: rec.seq,
        text: rec.text,
        char_start: rec.char_start,
        char_end: rec.char_end,
        kind: rec.kind,
      });
      for (const code of rec.codes) excerpt_stocks.push({ xid: rec.id, code });
      for (const cid of rec.cids) excerpt_concepts.push({ xid: rec.id, cid });
    }
    return { excerpts, excerpt_stocks, excerpt_concepts };
  }

  /* ------------------------- 内置自测 ------------------------- */

  function selftest() {
    const cases = [];
    function add(name, ok, detail) {
      cases.push({ name, ok: !!ok, detail: detail == null ? '' : String(detail) });
    }

    /* 1. 空快照 / 完全没有 excerpts 字段：不抛异常，size 为 0 */
    try {
      EXC.load(null);
      const a = EXC.size() === 0 && EXC.get('x') === null && EXC.ofNote(1).length === 0;
      EXC.load({});
      const b = EXC.size() === 0;
      EXC.load({ notes: [{ id: 1, date: '2026-01-01' }], stocks: [], concepts: [] });
      const c = EXC.size() === 0 && EXC.stats().dropped === 0;
      const snap = EXC.toSnapshot();
      const d = snap.excerpts.length === 0 && snap.excerpt_stocks.length === 0 &&
        snap.excerpt_concepts.length === 0;
      add('empty-snapshot', a && b && c && d,
        'null/空对象/无摘录字段均不抛异常，size=0，快照三数组为空');
    } catch (e) {
      add('empty-snapshot', false, '异常: ' + e.message);
    }

    /* 2. 缺字段 / 行级 null / 空对象：容错不崩 */
    try {
      EXC.load({
        notes: [{ id: 1, date: '2026-01-01' }],
        excerpts: [null, undefined, {}, { nid: 1 }],
        excerpt_stocks: [null, {}],
        excerpt_concepts: [null, {}],
      });
      const st = EXC.stats();
      add('missing-fields', EXC.size() === 1 && st.dropped >= 6,
        '有效摘录=' + st.excerpts + '，dropped=' + st.dropped + '（缺字段/空对象行被丢弃）');
    } catch (e) {
      add('missing-fields', false, '异常: ' + e.message);
    }

    /* 3. nid 非法（null / undefined / 空串 / 非数字）全部丢弃 */
    try {
      EXC.load({
        notes: [{ id: 1, date: '2026-01-01' }],
        excerpts: [
          { id: 'e1', nid: null, seq: 0, text: 'a' },
          { id: 'e2', nid: undefined, seq: 0, text: 'b' },
          { id: 'e3', nid: '', seq: 0, text: 'c' },
          { id: 'e4', nid: 'abc', seq: 0, text: 'd' },
          { id: 'e5', nid: 1, seq: 0, text: 'ok' },
        ],
      });
      const st = EXC.stats();
      add('nid-illegal', EXC.size() === 1 && st.dropped === 4 && EXC.get('e5') !== null,
        'dropped=' + st.dropped + '，仅合法 nid=1 的摘录保留');
    } catch (e) {
      add('nid-illegal', false, '异常: ' + e.message);
    }

    /* 4. id 缺失兜底：x_${nid}_${seq} */
    try {
      EXC.load({
        notes: [{ id: 7, date: '2026-02-01' }],
        excerpts: [{ nid: 7, seq: 3, text: 'fallback' }],
      });
      const rec = EXC.get('x_7_3');
      add('id-fallback', rec !== null && rec.id === 'x_7_3' && rec.text === 'fallback',
        '兜底 id=' + (rec && rec.id));
    } catch (e) {
      add('id-fallback', false, '异常: ' + e.message);
    }

    /* 5. seq 缺失与重复：有值按 seq 升序，缺失排末尾，并列按 id 升序 */
    try {
      EXC.load({
        notes: [{ id: 2, date: '2026-03-01' }],
        excerpts: [
          { id: 'a', nid: 2, seq: 2, text: 's2' },
          { id: 'b', nid: 2, seq: 0, text: 's0' },
          { id: 'c', nid: 2, seq: 2, text: 's2-dup' },
          { id: 'd', nid: 2, text: 'no-seq' },
          { id: 'e', nid: 2, seq: 1, text: 's1' },
        ],
      });
      const ids = EXC.ofNote(2).map((r) => r.id);
      const ok = JSON.stringify(ids) === JSON.stringify(['b', 'e', 'a', 'c', 'd']);
      add('seq-missing-and-duplicate', ok, '顺序=' + ids.join(','));
    } catch (e) {
      add('seq-missing-and-duplicate', false, '异常: ' + e.message);
    }

    /* 6. 未知 kind 原样保留 */
    try {
      EXC.load({
        notes: [{ id: 3, date: '2026-04-01' }],
        excerpts: [{ id: 'k1', nid: 3, seq: 0, text: 'x', kind: 'weird-xyz' }],
      });
      const k = EXC.get('k1').kind;
      add('unknown-kind', k === 'weird-xyz', 'kind=' + JSON.stringify(k));
    } catch (e) {
      add('unknown-kind', false, '异常: ' + e.message);
    }

    /* 7. char 位置非数字置 null；有效数字保留 */
    try {
      EXC.load({
        notes: [{ id: 4, date: '2026-05-01' }],
        excerpts: [{
          id: 'p1', nid: 4, seq: 0, text: 'pos',
          char_start: 'abc', char_end: null,
        }, {
          id: 'p2', nid: 4, seq: 1, text: 'pos2',
          char_start: '12', char_end: 45,
        }, {
          id: 'p3', nid: 4, seq: 2, text: 'pos3',
          char_start: 10, char_end: 20,
        }],
      });
      const p1 = EXC.get('p1');
      const p2 = EXC.get('p2');
      const p3 = EXC.get('p3');
      const ok = p1.char_start === null && p1.char_end === null &&
        p2.char_start === null && p2.char_end === 45 &&
        p3.char_start === 10 && p3.char_end === 20;
      add('char-non-numeric', ok,
        'p1=(' + p1.char_start + ',' + p1.char_end + ') p2=(' + p2.char_start + ',' +
        p2.char_end + ') p3=(' + p3.char_start + ',' + p3.char_end + ')');
    } catch (e) {
      add('char-non-numeric', false, '异常: ' + e.message);
    }

    /* 8. 孤立 xid 引用：提及行丢弃，不影响已有摘录 */
    try {
      EXC.load({
        notes: [{ id: 5, date: '2026-06-01' }],
        excerpts: [{ id: 'o1', nid: 5, seq: 0, text: 'orphan-check' }],
        excerpt_stocks: [{ xid: 'no-such', code: '300001' }, { xid: 'o1', code: '600519' }],
        excerpt_concepts: [{ xid: 'ghost', cid: 999 }, { xid: 'o1', cid: 12 }],
      });
      const st = EXC.stats();
      const ok = EXC.size() === 1 && st.dropped === 2 &&
        JSON.stringify(EXC.codesOf('o1')) === JSON.stringify(['600519']) &&
        JSON.stringify(EXC.cidsOf('o1')) === JSON.stringify([12]);
      add('orphan-reference', ok, 'dropped=' + st.dropped + '，codes=' +
        EXC.codesOf('o1').join('/') + '，cids=' + EXC.cidsOf('o1').join('/'));
    } catch (e) {
      add('orphan-reference', false, '异常: ' + e.message);
    }

    /* 9. 重复提及：(xid, code) / (xid, cid) 去重，顺序稳定 */
    try {
      EXC.load({
        notes: [{ id: 6, date: '2026-07-01' }],
        excerpts: [{ id: 'd1', nid: 6, seq: 0, text: 'dup' }],
        excerpt_stocks: [
          { xid: 'd1', code: '300001' },
          { xid: 'd1', code: '300001' },
          { xid: 'd1', code: ' 300001 ' },
          { xid: 'd1', code: '600519' },
        ],
        excerpt_concepts: [
          { xid: 'd1', cid: 22 },
          { xid: 'd1', cid: 22 },
          { xid: 'd1', cid: '7' },
        ],
      });
      const codes = EXC.codesOf('d1');
      const cids = EXC.cidsOf('d1');
      const st = EXC.stats();
      const ok = codes.length === 2 && codes[0] === '300001' && codes[1] === '600519' &&
        cids.length === 2 && st.stock_mentions === 2 && st.concept_mentions === 2;
      add('duplicate-mentions', ok, 'codes=' + codes.join('/') + '，cids=' + cids.join('/'));
    } catch (e) {
      add('duplicate-mentions', false, '异常: ' + e.message);
    }

    /* 10. ofCode / ofCid 排序：资料日期倒序 → nid 倒序 → seq 升序 */
    try {
      EXC.load({
        notes: [
          { id: 10, date: '2026-01-01' },
          { id: 11, date: '2026-03-01' },
          { id: 12, date: '2026-03-01' },
        ],
        excerpts: [
          { id: 's-old', nid: 10, seq: 0, text: 'old' },
          { id: 's-new-b', nid: 12, seq: 1, text: 'new-b' },
          { id: 's-new-a', nid: 12, seq: 0, text: 'new-a' },
          { id: 's-11', nid: 11, seq: 0, text: 'n11' },
        ],
        excerpt_stocks: [
          { xid: 's-old', code: '300001' },
          { xid: 's-new-b', code: '300001' },
          { xid: 's-new-a', code: '300001' },
          { xid: 's-11', code: '300001' },
        ],
        excerpt_concepts: [
          { xid: 's-old', cid: 5 },
          { xid: 's-new-b', cid: 5 },
          { xid: 's-new-a', cid: 5 },
          { xid: 's-11', cid: 5 },
        ],
      });
      const codeOrder = EXC.ofCode('300001').map((r) => r.id);
      const cidOrder = EXC.ofCid(5).map((r) => r.id);
      /* 2026-03-01: nid 12 在 11 前；nid 12 内 seq 0 在 1 前；最后 2026-01-01 */
      const ok = JSON.stringify(codeOrder) ===
        JSON.stringify(['s-new-a', 's-new-b', 's-11', 's-old']) &&
        JSON.stringify(cidOrder) === JSON.stringify(codeOrder);
      add('entity-date-sorting', ok, 'ofCode=' + codeOrder.join(',') + '，ofCid=' + cidOrder.join(','));
    } catch (e) {
      add('entity-date-sorting', false, '异常: ' + e.message);
    }

    /* 11. dropNote 级联：摘录与提及关系一并清理 */
    try {
      EXC.load({
        notes: [{ id: 20, date: '2026-08-01' }, { id: 21, date: '2026-08-02' }],
        excerpts: [
          { id: 'x20', nid: 20, seq: 0, text: 'drop-me' },
          { id: 'x21', nid: 21, seq: 0, text: 'keep-me' },
        ],
        excerpt_stocks: [
          { xid: 'x20', code: '300001' },
          { xid: 'x21', code: '300001' },
        ],
        excerpt_concepts: [
          { xid: 'x20', cid: 22 },
          { xid: 'x21', cid: 22 },
        ],
      });
      EXC.dropNote(20);
      const st = EXC.stats();
      const ok = EXC.size() === 1 && EXC.get('x20') === null &&
        EXC.codesOf('x20').length === 0 && EXC.cidsOf('x20').length === 0 &&
        EXC.ofCode('300001').length === 1 && EXC.ofCid(22).length === 1 &&
        st.stock_mentions === 1 && st.concept_mentions === 1;
      add('dropNote-cascade', ok, '级联后 size=' + EXC.size() +
        '，ofCode/ofCid 各剩 ' + EXC.ofCode('300001').length + ' 条');
    } catch (e) {
      add('dropNote-cascade', false, '异常: ' + e.message);
    }

    /* 12. toSnapshot 往返一致 */
    try {
      EXC.load({
        notes: [{ id: 30, date: '2026-09-01' }, { id: 31, date: '2026-09-02' }],
        excerpts: [
          { id: 'r1', nid: 30, seq: 1, text: 'round\ntrip', char_start: 3, char_end: 9, kind: 'quote' },
          { nid: 31, seq: 0, text: 'fallback-id' },
        ],
        excerpt_stocks: [{ xid: 'r1', code: '600519' }, { xid: 'x_31_0', code: '300001' }],
        excerpt_concepts: [{ xid: 'r1', cid: 22 }],
      });
      const before = EXC.toSnapshot();
      const stBefore = EXC.stats();
      EXC.load({ notes: [{ id: 30, date: '2026-09-01' }, { id: 31, date: '2026-09-02' }], ...before });
      const after = EXC.toSnapshot();
      const stAfter = EXC.stats();
      const ok = EXC.size() === 2 &&
        stBefore.excerpts === stAfter.excerpts &&
        stBefore.stock_mentions === stAfter.stock_mentions &&
        stBefore.concept_mentions === stAfter.concept_mentions &&
        JSON.stringify(before) === JSON.stringify(after) &&
        EXC.get('r1').text === 'round\ntrip';
      add('snapshot-roundtrip', ok, '往返 excerpts=' + after.excerpts.length +
        '，stocks=' + after.excerpt_stocks.length + '，concepts=' + after.excerpt_concepts.length);
    } catch (e) {
      add('snapshot-roundtrip', false, '异常: ' + e.message);
    }

    const ok = cases.every((c) => c.ok);
    return { ok, cases };
  }

  return {
    load, clear, size, stats, get, ofNote, ofCode, ofCid,
    codesOf, cidsOf, dropNote, toSnapshot, selftest,
  };
})();
