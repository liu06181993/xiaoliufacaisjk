package com.doubao.stockdb;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.res.Configuration;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.View;
import android.view.Window;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.List;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * 发财数据助手 · 壳工程
 * 界面全部在 assets/www 内（与浏览器版同一套代码），这里只提供原生能力：
 * 网络抓取（绕过 CORS）、剪贴板、文件保存、分享、外链打开、返回键托管。
 */
public class MainActivity extends Activity {

    private static final int REQ_FILE = 1001;

    /* 外部跳转白名单（v9.5）：只放行 App 真正会引用的站点，其余一律拦在本机内。
       要加站点先在这里加，不要在 JS 里硬写 openUrl。 */
    private static final String[] ALLOWED_HOSTS = {
            "eastmoney.com", "dfcfw.com", "doubaocdn.com", "feishu.cn", "feishu.com",
            "10jqka.com.cn", "hexun.com", "cninfo.com.cn"
    };

    private static boolean hostAllowed(String host) {
        if (host == null) return false;
        String h = host.toLowerCase();
        for (String ok : ALLOWED_HOSTS) {
            if (h.equals(ok) || h.endsWith("." + ok)) return true;
        }
        return false;
    }

    private WebView web;
    private ValueCallback<Uri[]> filePathCallback;
    private final Handler main = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        web = new WebView(this);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        /* 本地页面不得读取任意 file:// 资源、也不得跨域访问（安全审查 v9.5） */
        s.setAllowFileAccessFromFileURLs(false);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setTextZoom(100);
        s.setMediaPlaybackRequiresUserGesture(true);

        web.setBackgroundColor(isNight() ? 0xFF000000 : 0xFFF2F2F7);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.addJavascriptInterface(new Bridge(), "Native");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri u = request.getUrl();
                String scheme = u.getScheme();
                if (scheme == null) return true;
                String s0 = u.toString();
                /* 本机页面只认 assets/www 目录，其它 file:// 路径一律不放行 */
                if (s0.startsWith("file:///android_asset/www/")) return false;
                boolean http = "http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme);
                boolean mail = "mailto".equalsIgnoreCase(scheme);
                if (http) {
                    if (!hostAllowed(u.getHost())) {
                        toast("已拦截非白名单域名：" + u.getHost());
                        return true;
                    }
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, u));
                    } catch (Exception ignored) {
                    }
                    return true;
                }
                if (mail) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, u));
                    } catch (Exception ignored) {
                    }
                }
                return true;
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (filePathCallback != null) filePathCallback.onReceiveValue(null);
                filePathCallback = callback;
                try {
                    Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.setType("*/*");
                    intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                            "application/json", "application/gzip", "application/x-gzip",
                            "text/plain", "application/octet-stream"});
                    startActivityForResult(Intent.createChooser(intent, "选择数据文件"), REQ_FILE);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });

        applySystemBars();
        web.loadUrl("file:///android_asset/www/index.html");
    }

    /* 页面内提示（宿主层用；Bridge 里有同名方法，二者互不影响） */
    private void toast(final String msg) {
        try {
            Toast.makeText(this, msg, Toast.LENGTH_SHORT).show();
        } catch (Exception ignored) {
        }
    }

    private boolean isNight() {
        int mode = getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK;
        return mode == Configuration.UI_MODE_NIGHT_YES;
    }

    private void applySystemBars() {
        try {
            boolean night = isNight();
            int color = night ? 0xFF161617 : 0xFFF9F9F9;
            getWindow().setStatusBarColor(color);
            getWindow().setNavigationBarColor(color);
            View decor = getWindow().getDecorView();
            int flags = decor.getSystemUiVisibility();
            if (!night) flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            else flags &= ~View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !night) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            }
            decor.setSystemUiVisibility(flags);
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        applySystemBars();
        web.setBackgroundColor(isNight() ? 0xFF000000 : 0xFFF2F2F7);
        web.evaluateJavascript("window.__onSystemTheme && window.__onSystemTheme()", null);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_FILE) {
            if (filePathCallback == null) return;
            Uri[] result = null;
            if (resultCode == RESULT_OK && data != null && data.getData() != null) {
                result = new Uri[]{data.getData()};
            }
            filePathCallback.onReceiveValue(result);
            filePathCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript("(window.__back ? window.__back() : 'false')", value -> {
            if (value == null || !value.contains("true")) {
                MainActivity.super.onBackPressed();
            }
        });
    }

    @Override
    protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }

    /* ------------------------------------------------------------ 原生桥 */
    /* 桥只对本地可信页面开放：URL 必须是 assets/www 下的页面，否则一律拒绝（返回空/直接忽略） */
    private boolean trustedPage() {
        try {
            String u = web == null ? null : web.getUrl();
            return u != null && u.startsWith("file:///android_asset/www/");
        } catch (Exception e) {
            return false;
        }
    }

    private class Bridge {

        @JavascriptInterface
        public String platform() {
            return "android";
        }

        /** 当前应用版本号（versionName），失败返回空串 */
        @JavascriptInterface
        public String version() {
            try {
                return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            } catch (Exception e) {
                return "";
            }
        }

        /** 读取剪贴板文本（失败返回空串） */
        @JavascriptInterface
        public String readClipboard() {
            if (!trustedPage()) return "";
            try {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm == null || !cm.hasPrimaryClip()) return "";
                ClipData clip = cm.getPrimaryClip();
                if (clip == null || clip.getItemCount() == 0) return "";
                CharSequence t = clip.getItemAt(0).coerceToText(MainActivity.this);
                return t == null ? "" : t.toString();
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public void copy(final String text) {
            if (!trustedPage()) return;
            main.post(() -> {
                try {
                    ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                    if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("stockdb", text));
                    toast("已复制");
                } catch (Exception e) {
                    toast("复制失败");
                }
            });
        }

        @JavascriptInterface
        public void toast(final String msg) {
            main.post(() -> Toast.makeText(MainActivity.this, msg, Toast.LENGTH_SHORT).show());
        }

        @JavascriptInterface
        public void share(final String text) {
            if (!trustedPage()) return;
            main.post(() -> {
                try {
                    Intent i = new Intent(Intent.ACTION_SEND);
                    i.setType("text/plain");
                    i.putExtra(Intent.EXTRA_TEXT, text);
                    startActivity(Intent.createChooser(i, "分享"));
                } catch (Exception e) {
                    toast("无法分享");
                }
            });
        }

        @JavascriptInterface
        public void openUrl(final String url) {
            if (!trustedPage()) return;
            main.post(() -> {
                try {
                    Uri u = Uri.parse(url);
                    String scheme = u.getScheme();
                    /* 仅放行 http/https（忽略大小写）；javascript/intent/file/content/data 等一律拦截 */
                    boolean allowed = scheme != null
                            && ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme));
                    if (!allowed) {
                        toast("已拦截不支持的链接类型");
                        return;
                    }
                    if (!hostAllowed(u.getHost())) {
                        toast("已拦截非白名单域名：" + u.getHost());
                        return;
                    }
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (Exception e) {
                    toast("无法打开链接");
                }
            });
        }

        /** 保存文本文件到「下载」目录，返回结果描述 */
        @JavascriptInterface
        public String saveFile(final String name, final String content) {
            if (!trustedPage()) return "";
            try {
                byte[] bytes = content.getBytes(StandardCharsets.UTF_8);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ContentValues cv = new ContentValues();
                    cv.put(MediaStore.Downloads.DISPLAY_NAME, name);
                    cv.put(MediaStore.Downloads.MIME_TYPE, guessMime(name));
                    cv.put(MediaStore.Downloads.IS_PENDING, 1);
                    Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                    if (uri == null) return "保存失败：无法创建文件";
                    try (OutputStream os = getContentResolver().openOutputStream(uri)) {
                        if (os == null) return "保存失败";
                        os.write(bytes);
                    }
                    cv.clear();
                    cv.put(MediaStore.Downloads.IS_PENDING, 0);
                    getContentResolver().update(uri, cv, null, null);
                    return "已保存到「下载」/ " + name;
                } else {
                    File dir = getExternalFilesDir(Environment.DIRECTORY_DOCUMENTS);
                    if (dir == null) dir = getFilesDir();
                    if (!dir.exists()) dir.mkdirs();
                    File f = new File(dir, name);
                    try (FileOutputStream fos = new FileOutputStream(f)) {
                        fos.write(bytes);
                    }
                    return "已保存：" + f.getAbsolutePath();
                }
            } catch (Exception e) {
                return "保存失败：" + e.getMessage();
            }
        }

        /* ============ 大文件通道：下载到本地文件 + JS 分块读取 ============
         * 原因：核心包解压后约 2.4MB，一次性经 evaluateJavascript 回传会超出 WebView
         * 的 IPC 限制而静默失败（表现为 JS 侧一直等不到回调、最终“请求超时”）。
         * 因此改为：原生把内容落到应用私有文件，只回传一个很短的 JSON；
         * JS 侧再用 readChunkBase64 分块取回并自行拼接。
         */

        private File dlDir() {
            File dir = new File(getFilesDir(), "syncdl");
            if (!dir.exists()) dir.mkdirs();
            return dir;
        }

        private String safeName(String n) {
            return n == null ? "dl" : n.replaceAll("[^A-Za-z0-9._-]", "_");
        }

        /** 下载体积硬上限：64MB，超过立即中断 */
        private static final long MAX_DL_BYTES = 64L * 1024 * 1024;

        /** 下载 URL 到本地文件，完成后回调 window.__nativeCb(cbId, jsonString) */
        @JavascriptInterface
        public void fetchToFile(final String url, final String name, final String cbId) {
            new Thread(() -> {
                String json;
                long t0 = System.currentTimeMillis();
                Http.Result r = null;
                final File dir = dlDir();
                final File target = new File(dir, safeName(name));
                final File part = new File(dir, safeName(name) + ".part");
                boolean done = false;
                try {
                    /* 自写客户端：IPv4 优先 + 逐 IP 快速回退，避免移动数据下 IPv6 卡死 */
                    r = Http.get(url, 6000, 60000);
                    if (!(r.code >= 200 && r.code < 300)) {
                        throw new java.io.IOException("HTTP " + r.code);
                    }
                    InputStream is = r.body;
                    boolean selfGzip = false;
                    if (is != null) {
                        BufferedInputStream bis = new BufferedInputStream(is, 32768);
                        bis.mark(2);
                        int b1 = bis.read();
                        int b2 = bis.read();
                        bis.reset();
                        /* 包体本身是 .gz，按文件头解压；不是 gzip 就原样写入 */
                        if (b1 == 0x1f && b2 == 0x8b) {
                            is = new java.util.zip.GZIPInputStream(bis, 32768);
                            selfGzip = true;
                        } else {
                            is = bis;
                        }
                    }
                    long total = 0;
                    /* 先写 .part 临时文件，全部校验通过才改名到正式文件 */
                    if (is != null) {
                        try (FileOutputStream fos = new FileOutputStream(part)) {
                            byte[] buf = new byte[65536];
                            int n;
                            while ((n = is.read(buf)) > 0) {
                                total += n;
                                if (total > MAX_DL_BYTES) {
                                    throw new java.io.IOException("文件超过 64MB 上限");
                                }
                                fos.write(buf, 0, n);
                            }
                        }
                    }
                    /* Content-Length 校验：自行解压后 total 是解压后大小，与压缩前长度不等，故跳过 */
                    if (!selfGzip && r.bytes >= 0 && total != r.bytes) {
                        throw new java.io.IOException("下载不完整（期望 " + r.bytes + "，实际 " + total + "）");
                    }
                    /* 原子落盘：先删旧文件再 rename，rename 失败回退 copy；任一步失败都不留半截正式文件 */
                    if (target.exists() && !target.delete()) {
                        throw new java.io.IOException("无法删除旧文件");
                    }
                    if (!part.renameTo(target)) {
                        try (java.io.FileInputStream in = new java.io.FileInputStream(part);
                             FileOutputStream out = new FileOutputStream(target)) {
                            byte[] buf = new byte[65536];
                            int n;
                            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                        } catch (java.io.IOException copyEx) {
                            if (target.exists()) target.delete();
                            throw new java.io.IOException("落盘失败：" + copyEx.getMessage());
                        }
                    }
                    done = true;
                    json = "{\"ok\":true,\"code\":" + r.code + ",\"bytes\":" + total
                            + ",\"ms\":" + (System.currentTimeMillis() - t0)
                            + ",\"ip\":\"" + String.valueOf(r.remoteIp).replace("\"", "'") + "\"}";
                } catch (java.io.EOFException e) {
                    /* gzip 解压遇到 EOF：数据流截断，报错并删除临时文件 */
                    String msg = "gzip 数据流截断" + (e.getMessage() == null ? "" : "：" + e.getMessage());
                    json = "{\"ok\":false,\"code\":0,\"err\":\"" + msg.replace("\"", "'") + "\"}";
                } catch (java.io.IOException e) {
                    String msg = e.getClass().getSimpleName()
                            + (e.getMessage() == null ? "" : ": " + e.getMessage());
                    json = "{\"ok\":false,\"code\":0,\"err\":\"" + msg.replace("\"", "'") + "\"}";
                } catch (Exception e) {
                    String msg = e.getClass().getSimpleName()
                            + (e.getMessage() == null ? "" : ": " + e.getMessage());
                    json = "{\"ok\":false,\"code\":0,\"err\":\"" + msg.replace("\"", "'") + "\"}";
                } finally {
                    if (!done && part.exists()) part.delete();
                    if (r != null) r.close();
                }
                final String fJson = json;
                main.post(() -> {
                    try {
                        web.evaluateJavascript("window.__nativeCb && window.__nativeCb("
                                + cbId + "," + JSONObject.quote(fJson) + ")", null);
                    } catch (Exception ignored) {
                    }
                });
            }).start();
        }

        /** 分阶段回报：同一 cbId 多次回调，最后一条 stage=done */
        private void sendCb(String cbId, String json) {
            main.post(() -> {
                try {
                    web.evaluateJavascript("window.__nativeCb && window.__nativeCb("
                            + cbId + "," + JSONObject.quote(json) + ")", null);
                } catch (Exception ignored) {
                }
            });
        }

        private static String jstr(String v) {
            return v == null ? "" : v.replace("\\", "/").replace("\"", "'");
        }

        /**
         * 网络自检：分阶段实时回报（域名解析 → 逐地址连通性 → 完整请求），
         * 每完成一步就回调一次，即使后面卡住也能看到卡在哪。
         * window.__nativeCb(cbId, json)，最后一条带 "stage":"done"
         */
        @JavascriptInterface
        public void probe(final String url, final String cbId) {
            new Thread(() -> {
                java.util.concurrent.ExecutorService ex = java.util.concurrent.Executors.newSingleThreadExecutor();
                try {
                    URL u = new URL(url);
                    final String host = u.getHost();
                    sendCb(cbId, "{\"stage\":\"start\",\"host\":\"" + jstr(host) + "\",\"url\":\"" + jstr(url) + "\"}");

                    /* 1) 域名解析，单独给 10 秒超时 */
                    long t0 = System.currentTimeMillis();
                    List<InetAddress> order;
                    try {
                        java.util.concurrent.Future<List<InetAddress>> fut =
                                ex.submit(() -> Http.resolveOrder(host));
                        order = fut.get(10, java.util.concurrent.TimeUnit.SECONDS);
                    } catch (Exception e) {
                        sendCb(cbId, "{\"stage\":\"dns\",\"ok\":false,\"err\":\"域名解析超时或失败（"
                                + jstr(e.getClass().getSimpleName()) + "）\",\"ms\":"
                                + (System.currentTimeMillis() - t0) + "}");
                        sendCb(cbId, "{\"stage\":\"done\",\"ok\":false,\"err\":\"域名解析失败\"}");
                        return;
                    }
                    StringBuilder dns = new StringBuilder("[");
                    for (int i = 0; i < order.size(); i++) {
                        InetAddress a = order.get(i);
                        if (i > 0) dns.append(",");
                        dns.append("{\"ip\":\"").append(a.getHostAddress())
                           .append("\",\"v6\":").append(!(a instanceof Inet4Address)).append("}");
                    }
                    dns.append("]");
                    sendCb(cbId, "{\"stage\":\"dns\",\"ok\":true,\"host\":\"" + jstr(host)
                            + "\",\"dns\":" + dns + ",\"ms\":" + (System.currentTimeMillis() - t0) + "}");

                    /* 2) 逐个地址测 TCP：端口按 URL 计算（显式端口优先，https→443，http→80，其它兜底 443），最多前 3 个，每个 4 秒 */
                    int tcpPort = u.getPort() > 0 ? u.getPort()
                            : ("https".equalsIgnoreCase(u.getProtocol()) ? 443
                            : ("http".equalsIgnoreCase(u.getProtocol()) ? 80 : 443));
                    int limit = Math.min(order.size(), 3);
                    for (int i = 0; i < limit; i++) {
                        InetAddress a = order.get(i);
                        long t1 = System.currentTimeMillis();
                        boolean ok = false;
                        String err = "";
                        Socket sk = new Socket();
                        try {
                            sk.connect(new InetSocketAddress(a, tcpPort), 4000);
                            ok = true;
                        } catch (Exception e) {
                            err = (e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage())
                                    + "（" + host + ":" + tcpPort + "）";
                        } finally {
                            try {
                                sk.close();
                            } catch (Exception ignored) {
                            }
                        }
                        sendCb(cbId, "{\"stage\":\"tcp\",\"ip\":\"" + a.getHostAddress()
                                + "\",\"host\":\"" + jstr(host) + "\",\"port\":" + tcpPort
                                + ",\"ok\":" + ok + ",\"ms\":" + (System.currentTimeMillis() - t1)
                                + ",\"err\":\"" + jstr(err) + "\",\"index\":" + i + ",\"total\":" + limit + "}");
                    }

                    /* 3) 完整请求（直连 → 代理 → HttpURLConnection 兜底都在 Http.get 里） */
                    long t2 = System.currentTimeMillis();
                    Http.Result r = null;
                    try {
                        r = Http.get(url, 6000, 45000);
                        long got = 0;
                        try {
                            byte[] buf = new byte[65536];
                            int n;
                            while ((n = r.body.read(buf)) > 0) got += n;
                        } catch (Exception ignored) {
                        }
                        sendCb(cbId, "{\"stage\":\"http\",\"ok\":" + (r.code >= 200 && r.code < 300)
                                + ",\"code\":" + r.code + ",\"ip\":\"" + jstr(r.remoteIp)
                                + "\",\"bytes\":" + got + ",\"ms\":" + (System.currentTimeMillis() - t2) + "}");
                        sendCb(cbId, "{\"stage\":\"done\",\"ok\":true}");
                    } catch (Exception e) {
                        String msg = e.getClass().getSimpleName()
                                + (e.getMessage() == null ? "" : ": " + e.getMessage());
                        sendCb(cbId, "{\"stage\":\"http\",\"ok\":false,\"err\":\"" + jstr(msg)
                                + "\",\"ms\":" + (System.currentTimeMillis() - t2) + "}");
                        sendCb(cbId, "{\"stage\":\"done\",\"ok\":false,\"err\":\"" + jstr(msg) + "\"}");
                    } finally {
                        if (r != null) r.close();
                    }
                } catch (Exception e) {
                    String msg = e.getClass().getSimpleName()
                            + (e.getMessage() == null ? "" : ": " + e.getMessage());
                    sendCb(cbId, "{\"stage\":\"done\",\"ok\":false,\"err\":\"" + jstr(msg) + "\"}");
                } finally {
                    ex.shutdownNow();
                }
            }).start();
        }

        /** 本地文件字节数，不存在返回 -1 */
        @JavascriptInterface
        public long fileSize(final String name) {
            try {
                File f = new File(dlDir(), safeName(name));
                return f.exists() ? f.length() : -1;
            } catch (Exception e) {
                return -1;
            }
        }

        /** 读取文件的一段，返回 Base64（二进制安全，按字节切分不会截断多字节字符） */
        @JavascriptInterface
        public String readChunkBase64(final String name, final int offset, final int len) {
            try {
                File f = new File(dlDir(), safeName(name));
                if (!f.exists()) return "";
                int cap = Math.max(1, Math.min(len, 196608));
                byte[] buf = new byte[cap];
                try (java.io.RandomAccessFile raf = new java.io.RandomAccessFile(f, "r")) {
                    raf.seek(offset);
                    int n = raf.read(buf, 0, cap);
                    if (n <= 0) return "";
                    byte[] part = n == cap ? buf : java.util.Arrays.copyOf(buf, n);
                    return android.util.Base64.encodeToString(part, android.util.Base64.NO_WRAP);
                }
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public void deleteFile(final String name) {
            try {
                new File(dlDir(), safeName(name)).delete();
            } catch (Exception ignored) {
            }
        }

        /**
         * 抓取远程数据（快照同步）。在 JavaBridge 线程上执行，结果回传 JS 回调。
         * window.__nativeCb(cbId, ok, payload)
         */
        @JavascriptInterface
        public void fetchUrl(final String url, final String cbId) {
            new Thread(() -> {
                String payload = "";
                boolean ok = false;
                HttpURLConnection conn = null;
                try {
                    URL u = new URL(url);
                    conn = (HttpURLConnection) u.openConnection();
                    conn.setInstanceFollowRedirects(true);
                    conn.setConnectTimeout(20000);
                    conn.setReadTimeout(60000);
                    conn.setRequestProperty("User-Agent", "StockDB/1.1 (Android)");
                    conn.setRequestProperty("Accept", "application/json,text/plain,*/*");
                    /* 同步包是 JSON，gzip 后只有原来的三成左右 */
                    conn.setRequestProperty("Accept-Encoding", "gzip");
                    int code = conn.getResponseCode();
                    InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
                    if (is != null) {
                        /* 同步包是预先压好的 .gz，按文件头判断，避免依赖服务端 Content-Encoding */
                        java.io.BufferedInputStream bis = new java.io.BufferedInputStream(is, 16384);
                        bis.mark(2);
                        int b1 = bis.read();
                        int b2 = bis.read();
                        bis.reset();
                        if (b1 == 0x1f && b2 == 0x8b) {
                            is = new java.util.zip.GZIPInputStream(bis, 16384);
                        } else {
                            is = bis;
                        }
                    }
                    StringBuilder sb = new StringBuilder();
                    if (is != null) {
                        try (BufferedReader br = new BufferedReader(
                                new InputStreamReader(is, StandardCharsets.UTF_8))) {
                            char[] buf = new char[16384];
                            int n;
                            while ((n = br.read(buf)) > 0) sb.append(buf, 0, n);
                        }
                    }
                    payload = sb.toString();
                    ok = code >= 200 && code < 300;
                    if (!ok) payload = "HTTP " + code;
                } catch (Exception e) {
                    payload = "网络错误：" + (e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage());
                } finally {
                    if (conn != null) conn.disconnect();
                }
                final boolean fOk = ok;
                final String fPayload = payload;
                main.post(() -> {
                    try {
                        String js = "window.__nativeCb && window.__nativeCb(" + cbId + ","
                                + (fOk ? "true" : "false") + "," + JSONObject.quote(fPayload) + ")";
                        web.evaluateJavascript(js, null);
                    } catch (Exception ignored) {
                    }
                });
            }).start();
        }
    }

    private static String guessMime(String name) {
        if (name.endsWith(".json")) return "application/json";
        if (name.endsWith(".csv")) return "text/csv";
        return "text/plain";
    }
}
