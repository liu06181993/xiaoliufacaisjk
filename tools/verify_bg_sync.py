#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证后台同步：进度条、后台不阻塞、结果弹窗（成功/失败）、网络自检弹窗。"""
import asyncio, gzip, json, os, subprocess, sys, time
from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
GZ = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/mobile/upload/core.json.gz"
OUT = "/tmp/shots_sync"; os.makedirs(OUT, exist_ok=True)
RAW = gzip.open(GZ, "rb").read()

def shim(mode):
    return """
window.__cbs = window.__cbs || {}; window.__files = window.__files || {};
window.__mode = '%s';
window.Native = {
  platform: () => 'android', version: () => '2.1.261208',
  fetchToFile: (url, name, cbId) => {
    if (window.__mode === 'fail') { setTimeout(() => window.__nativeCb(cbId, JSON.stringify({ok:false, code:0, err:'connect timed out（2409:8900:2a10:2::1）'})), 60); return; }
    if (window.__mode === 'slow') setTimeout(() => window.__nativeCb(cbId, JSON.stringify({ok:true, code:200, bytes:__LEN__, ms:900, ip:'110.76.186.66'})), 1200);
    else setTimeout(() => window.__nativeCb(cbId, JSON.stringify({ok:true, code:200, bytes:__LEN__, ms:120, ip:'110.76.186.66'})), 60);
    window.__files[name] = new Uint8Array(__B64__);
  },
  fileSize: (n) => (window.__files[n] ? window.__files[n].length : -1),
  readChunkBase64: (n, off, len) => { const f = window.__files[n]; if (!f) return '';
    const p = f.subarray(off, Math.min(off + len, f.length)); let s = '';
    for (let i = 0; i < p.length; i += 8192) s += String.fromCharCode.apply(null, p.subarray(i, i + 8192));
    return btoa(s); },
  deleteFile: (n) => { delete window.__files[n]; },
  probe: (url, cbId) => {
    const send = (o, ms) => setTimeout(() => window.__nativeCb(cbId, JSON.stringify(o)), ms);
    send({stage:'start', host:'aka.doubaocdn.com', url}, 20);
    send({stage:'dns', ok:true, host:'aka.doubaocdn.com', ms:38,
          dns:[{ip:'110.76.186.66', v6:false}, {ip:'2409:8900:2a10:2::1', v6:true}]}, 120);
    send({stage:'tcp', ip:'110.76.186.66', ok:true, ms:45, err:'', index:0, total:2}, 220);
    send({stage:'tcp', ip:'2409:8900:2a10:2::1', ok:false, ms:4000, err:'connect timed out', index:1, total:2}, 600);
    send({stage:'http', ok:true, code:200, ip:'110.76.186.66', bytes:790123, ms:130}, 900);
    send({stage:'done', ok:true}, 950);
  },
};
""" % mode

async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8801", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    errors, info = [], {}
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        pg = await ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await pg.goto("http://127.0.0.1:8801/index.html")
        await pg.wait_for_function("window.__ready === true")

        # ---------- 成功路径（模拟慢速，验证后台不阻塞） ----------
        await pg.evaluate(shim("slow").replace("__LEN__", str(len(RAW))).replace("__B64__", json.dumps(list(RAW))))
        await pg.evaluate("() => go('settings')")
        await pg.wait_for_timeout(200)
        await pg.evaluate("() => startSync(DEFAULT_SYNC)")
        # 同步进行中：立刻可以切页面操作
        await pg.wait_for_timeout(150)
        info["running_after_start"] = await pg.evaluate("() => Sync.running")
        info["bar_visible"] = await pg.evaluate("() => !!document.querySelector('#syncbar')")
        info["bar_text"] = await pg.evaluate("() => document.querySelector('#syncbar .syncbar-text')?.textContent || ''")
        await pg.evaluate("() => go('concepts')")
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=f"{OUT}/01_running_bar.png")
        info["still_running_while_browsing"] = await pg.evaluate("() => Sync.running")
        info["can_browse"] = await pg.evaluate("() => document.querySelectorAll('.row').length > 0")
        # 等完成
        await pg.wait_for_function("() => !Sync.running", timeout=30000)
        await pg.wait_for_timeout(500)
        info["result"] = await pg.evaluate("() => Sync.result")
        info["sheet_title"] = await pg.evaluate("() => document.querySelector('.sheet .title')?.textContent || ''")
        info["bar_gone"] = await pg.evaluate("() => !document.querySelector('#syncbar')")
        await pg.screenshot(path=f"{OUT}/02_done_sheet.png")
        # 关掉弹窗后数据仍在
        await pg.evaluate("() => document.querySelector('.sheet-nav .strong').click()")
        await pg.wait_for_timeout(400)
        info["stocks_after"] = await pg.evaluate("() => DB.stocks.size")

        # ---------- 失败路径 ----------
        await pg.evaluate(shim("fail").replace("__LEN__", "0").replace("__B64__", "[]"))
        await pg.evaluate("() => startSync(DEFAULT_SYNC)")
        await pg.wait_for_function("() => !Sync.running", timeout=20000)
        await pg.wait_for_timeout(500)
        info["fail_sheet_title"] = await pg.evaluate("() => document.querySelector('.sheet .title')?.textContent || ''")
        info["fail_error"] = await pg.evaluate("() => Sync.error")
        info["fail_kind"] = await pg.evaluate("() => Sync.kind")
        await pg.screenshot(path=f"{OUT}/03_fail_sheet.png")

        # ---------- 网络自检 ----------
        await pg.evaluate("() => { closeAllSheets(); runProbe(DEFAULT_SYNC); }")
        await pg.wait_for_timeout(400)
        info["probe_stage1"] = await pg.evaluate("() => document.querySelector('.sheet-body')?.innerText || ''")
        await pg.screenshot(path=f"{OUT}/04_probe_mid.png")
        await pg.wait_for_timeout(1200)
        info["probe_title"] = await pg.evaluate("() => document.querySelector('.sheet .title')?.textContent || ''")
        info["probe_final"] = await pg.evaluate("() => document.querySelector('.sheet-body')?.innerText || ''")
        await pg.screenshot(path=f"{OUT}/04_probe.png")

        # ---------- 重复点击保护 ----------
        await pg.evaluate("() => { closeAllSheets(); startSync(DEFAULT_SYNC); startSync(DEFAULT_SYNC); }")
        info["guard_toast"] = await pg.evaluate("() => document.querySelector('#toastHost')?.textContent || ''")
        await pg.wait_for_function("() => !Sync.running", timeout=20000)
        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors[:6], "info": info}, ensure_ascii=False, indent=2))

asyncio.run(main())
