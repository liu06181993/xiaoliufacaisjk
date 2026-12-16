#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证「原生下载到文件 + 分块读取」通道：用真实 core.json.gz 模拟 Native 接口。"""
import asyncio, base64, gzip, json, os, subprocess, sys, time
from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
GZ = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/mobile/upload/core.json.gz"
OUT = "/tmp/shots_native"; os.makedirs(OUT, exist_ok=True)
RAW = gzip.open(GZ, "rb").read()

SHIM = """
window.__cbs = window.__cbs || {};
window.__files = window.__files || {};
window.Native = {
  platform: () => 'android',
  version: () => '1.2.261208',
  fetchToFile: (url, name, cbId) => {
    setTimeout(() => window.__nativeCb(cbId, JSON.stringify({ok:true, code:200, bytes:__LEN__, ms:120, host:'p6-flow-sign.byteimg.com'})), 30);
    window.__files[name] = new Uint8Array(__B64__);
  },
  fileSize: (name) => (window.__files[name] ? window.__files[name].length : -1),
  readChunkBase64: (name, off, len) => {
    const f = window.__files[name];
    if (!f) return '';
    const part = f.subarray(off, Math.min(off + len, f.length));
    let s = '';
    for (let i = 0; i < part.length; i += 8192) s += String.fromCharCode.apply(null, part.subarray(i, i + 8192));
    return btoa(s);
  },
  deleteFile: (name) => { delete window.__files[name]; },
};
"""

async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8799", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    errors, info = [], {}
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox"])
        pg = await (await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)).new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await pg.goto("http://127.0.0.1:8799/index.html")
        await pg.wait_for_function("window.__ready === true")
        shim = SHIM.replace("__LEN__", str(len(RAW))).replace("__B64__", json.dumps(list(RAW)))
        await pg.evaluate(shim)

        t0 = time.time()
        res = await pg.evaluate("""async () => {
          try {
            const text = await fetchText('https://aka.doubaocdn.com/s/xxxx');
            const snap = JSON.parse(text);
            await applySnapshot(snap);
            render();
            return { ok: true, stocks: snap.stocks.length, concepts: snap.concepts.length,
                     shards: Object.keys(snap.shards).length,
                     filesLeft: Object.keys(window.__files).length };
          } catch (e) { return { ok: false, err: String(e && e.message || e) }; }
        }""")
        info["sync"] = res
        info["ms"] = int((time.time() - t0) * 1000)

        # 计数是否正确（未加载分片时也能显示真实概念数）
        info["counts"] = await pg.evaluate("() => ({ stock: [...DB.stocks.values()][0].name, n: conceptCountOfCode('000002.SZ') })")
        await pg.screenshot(path=f"{OUT}/01_after_sync.png")

        # 错误分支：模拟 HTTP 404 与超时
        info["http404"] = await pg.evaluate("""async () => {
          window.Native.fetchToFile = (url, name, cbId) => {
            setTimeout(() => window.__nativeCb(cbId, JSON.stringify({ok:false, code:404, err:''})), 10);
          };
          try { await fetchText('x'); return 'no error'; }
          catch (e) { return String(e.message); }
        }""")
        info["neterr"] = await pg.evaluate("""async () => {
          window.Native.fetchToFile = (url, name, cbId) => {
            setTimeout(() => window.__nativeCb(cbId, JSON.stringify({ok:false, code:0, err:'Unable to resolve host'})), 10);
          };
          try { await fetchText('x'); return 'no error'; }
          catch (e) { return String(e.message); }
        }""")
        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors[:6], "info": info}, ensure_ascii=False, indent=2))

asyncio.run(main())
