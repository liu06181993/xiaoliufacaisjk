package com.doubao.stockdb;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.ProxySelector;
import java.net.HttpURLConnection;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.zip.GZIPInputStream;

import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/**
 * 极简 HTTP/1.1 客户端：IPv4 优先、逐个地址快速回退、手动跟随重定向。
 *
 * 为什么不直接用 HttpURLConnection：
 * 部分国产 ROM 在移动数据下会先拿到不可达的 IPv6 地址，HttpURLConnection 没有
 * Happy Eyeballs 机制，会在第一个地址上把 connectTimeout 耗尽，表现为「连接超时」。
 * 这里按 IPv4 优先排序，逐个地址尝试，每个地址给较短的连接超时，失败立刻换下一个。
 *
 * 只实现 GET，够本应用使用：Connection: close，body 读到 EOF 或按长度/分块读。
 */
public class Http {

    public static class Result {
        public int code;
        public String finalUrl;
        public String remoteIp;
        public long bytes;
        public long ms;
        public InputStream body;
        public Socket socket;
        public HttpURLConnection huc;

        public void close() {
            try {
                if (huc != null) huc.disconnect();
            } catch (Exception ignored) {
            }
            try {
                if (body != null) body.close();
            } catch (Exception ignored) {
            }
            try {
                if (socket != null) socket.close();
            } catch (Exception ignored) {
            }
        }
    }

    private static final int MAX_HEADER = 64 * 1024;
    private static final int MAX_REDIRECTS = 6;

    /** 一次请求的结果（不跟随重定向） */
    private static class Hop {
        int code;
        String location;
        String remoteIp;
        long bytes;
        long ms;
        InputStream body;
        Socket socket;

        void close() {
            try {
                if (body != null) body.close();
            } catch (Exception ignored) {
            }
            try {
                if (socket != null) socket.close();
            } catch (Exception ignored) {
            }
        }
    }

    public static Result get(String url, int connectTimeoutMs, int readTimeoutMs) throws IOException {
        IOException direct = null;
        try {
            return getDirect(url, connectTimeoutMs, readTimeoutMs);
        } catch (IOException e) {
            direct = e;
        }
        /* 直连失败：改用 HttpURLConnection 兜底（它会走系统代理与系统网络栈） */
        try {
            return getHuc(url, connectTimeoutMs, readTimeoutMs);
        } catch (IOException e2) {
            IOException out = new IOException(direct.getMessage() + "；兜底连接也失败：" + e2.getMessage());
            out.initCause(direct);
            throw out;
        }
    }

    /** 直连：IPv4 优先、逐地址回退、必要时走系统 HTTP 代理隧道 */
    private static Result getDirect(String url, int connectTimeoutMs, int readTimeoutMs) throws IOException {
        String cur = url;
        for (int i = 0; i <= MAX_REDIRECTS; i++) {
            Hop h = request(cur, connectTimeoutMs, readTimeoutMs);
            if (h.code >= 300 && h.code < 400 && h.location != null && !h.location.isEmpty()) {
                String next = resolve(cur, h.location);
                h.close();
                cur = next;
                continue;
            }
            Result r = new Result();
            r.code = h.code;
            r.finalUrl = cur;
            r.remoteIp = h.remoteIp;
            r.bytes = h.bytes;
            r.ms = h.ms;
            r.body = h.body;
            r.socket = h.socket;
            return r;
        }
        throw new IOException("重定向次数过多");
    }

    /** 解析域名并返回「IPv4 在前」的地址顺序，供连接与自检使用 */
    public static List<InetAddress> resolveOrder(String host) throws IOException {
        InetAddress[] all = InetAddress.getAllByName(host);
        List<InetAddress> v4 = new ArrayList<>();
        List<InetAddress> v6 = new ArrayList<>();
        for (InetAddress a : all) {
            if (a instanceof Inet4Address) v4.add(a);
            else v6.add(a);
        }
        v4.addAll(v6);
        return v4;
    }

    private static String resolve(String base, String loc) {
        try {
            return new URL(new URL(base), loc).toString();
        } catch (Exception e) {
            return loc;
        }
    }

    private static Hop request(String urlStr, int connectTimeoutMs, int readTimeoutMs) throws IOException {
        long t0 = System.currentTimeMillis();
        URL u = new URL(urlStr);
        String host = u.getHost();
        boolean https = "https".equalsIgnoreCase(u.getProtocol());
        int port = u.getPort() > 0 ? u.getPort() : (https ? 443 : 80);
        String path = u.getFile();
        if (path == null || path.isEmpty()) path = "/";

        List<InetAddress> order = resolveOrder(host);
        Socket sock = null;
        IOException fail = null;
        String ip = "";
        /* 第一轮：直连，IPv4 优先 */
        for (InetAddress a : order) {
            Socket s = new Socket();
            try {
                s.connect(new InetSocketAddress(a, port), connectTimeoutMs);
                s.setSoTimeout(readTimeoutMs);
                if (https) {
                    SSLSocketFactory f = (SSLSocketFactory) SSLSocketFactory.getDefault();
                    SSLSocket ss = (SSLSocket) f.createSocket(s, host, port, true);
                    SSLParameters p = ss.getSSLParameters();
                    p.setEndpointIdentificationAlgorithm("HTTPS");
                    ss.setSSLParameters(p);
                    ss.startHandshake();
                    s = ss;
                }
                sock = s;
                ip = a.getHostAddress();
                break;
            } catch (Exception e) {
                try {
                    s.close();
                } catch (Exception ignored) {
                }
                String m = e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
                fail = new IOException(m + "（" + a.getHostAddress() + "）");
            }
        }
        /* 第二轮：系统 HTTP 代理（浏览器能下载而 App 直连失败时，多半是代理） */
        if (sock == null) {
            Proxy proxy = pickProxy(u);
            if (proxy != null) {
                try {
                    sock = connectViaProxy(proxy, host, port, https, connectTimeoutMs);
                    InetSocketAddress pa = (InetSocketAddress) proxy.address();
                    ip = "代理 " + pa.getAddress().getHostAddress() + ":" + pa.getPort();
                } catch (Exception e) {
                    String m = e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
                    fail = new IOException("代理连接失败：" + m);
                }
            }
        }
        if (sock == null) {
            throw fail != null ? fail : new IOException("无法连接 " + host);
        }

        String hostHeader = u.getPort() > 0 ? host + ":" + u.getPort() : host;
        String req = "GET " + path + " HTTP/1.1\r\n"
                + "Host: " + hostHeader + "\r\n"
                + "User-Agent: StockDB/1.2 (Android)\r\n"
                + "Accept: application/json,text/plain,*/*\r\n"
                + "Accept-Encoding: identity\r\n"
                + "Connection: close\r\n\r\n";
        OutputStream os = sock.getOutputStream();
        os.write(req.getBytes(StandardCharsets.UTF_8));
        os.flush();

        BufferedInputStream in = new BufferedInputStream(sock.getInputStream(), 32768);
        String statusLine = readLine(in);
        if (statusLine == null || !statusLine.startsWith("HTTP/")) {
            try {
                sock.close();
            } catch (Exception ignored) {
            }
            throw new IOException("响应格式异常");
        }
        int code;
        try {
            String[] parts = statusLine.split(" ");
            code = Integer.parseInt(parts.length > 1 ? parts[1] : "0");
        } catch (Exception e) {
            try {
                sock.close();
            } catch (Exception ignored) {
            }
            throw new IOException("无法解析状态码");
        }

        String location = null;
        boolean chunked = false;
        boolean gzip = false;
        long clen = -1;
        String line;
        while ((line = readLine(in)) != null && !line.isEmpty()) {
            int i = line.indexOf(':');
            if (i <= 0) continue;
            String k = line.substring(0, i).trim().toLowerCase(Locale.US);
            String v = line.substring(i + 1).trim();
            if ("location".equals(k)) {
                location = v;
            } else if ("transfer-encoding".equals(k)) {
                chunked = v.toLowerCase(Locale.US).contains("chunked");
            } else if ("content-encoding".equals(k)) {
                gzip = v.toLowerCase(Locale.US).contains("gzip");
            } else if ("content-length".equals(k)) {
                try {
                    clen = Long.parseLong(v);
                } catch (Exception ignored) {
                }
            }
        }

        InputStream body;
        if (chunked) body = new ChunkedInputStream(in);
        else if (clen >= 0) body = new BoundedInputStream(in, clen);
        else body = in;
        if (gzip) body = new GZIPInputStream(body, 32768);

        Hop h = new Hop();
        h.code = code;
        h.location = location;
        h.body = body;
        h.socket = sock;
        h.remoteIp = ip;
        h.bytes = clen;
        h.ms = System.currentTimeMillis() - t0;
        return h;
    }

    private static Proxy pickProxy(URL u) {
        try {
            List<Proxy> list = ProxySelector.getDefault().select(u.toURI());
            for (Proxy p : list) {
                if (p != null && p.type() == Proxy.Type.HTTP
                        && p.address() instanceof InetSocketAddress) {
                    return p;
                }
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    /** 经 HTTP 代理建连；https 用 CONNECT 隧道 */
    private static Socket connectViaProxy(Proxy proxy, String host, int port, boolean https, int timeoutMs)
            throws IOException {
        InetSocketAddress pa = (InetSocketAddress) proxy.address();
        Socket s = new Socket();
        s.connect(new InetSocketAddress(pa.getAddress(), pa.getPort()), timeoutMs);
        s.setSoTimeout(30000);
        if (!https) return s;
        OutputStream os = s.getOutputStream();
        String req = "CONNECT " + host + ":" + port + " HTTP/1.1\r\n"
                + "Host: " + host + ":" + port + "\r\n"
                + "Proxy-Connection: keep-alive\r\n\r\n";
        os.write(req.getBytes(StandardCharsets.UTF_8));
        os.flush();
        BufferedInputStream in = new BufferedInputStream(s.getInputStream(), 8192);
        String status = readLine(in);
        if (status == null || !status.contains(" 200")) {
            try {
                s.close();
            } catch (Exception ignored) {
            }
            throw new IOException("代理拒绝：" + status);
        }
        String line;
        while ((line = readLine(in)) != null && !line.isEmpty()) {
            /* 跳过响应头 */
        }
        SSLSocketFactory f = (SSLSocketFactory) SSLSocketFactory.getDefault();
        SSLSocket ss = (SSLSocket) f.createSocket(s, host, port, true);
        SSLParameters p = ss.getSSLParameters();
        p.setEndpointIdentificationAlgorithm("HTTPS");
        ss.setSSLParameters(p);
        ss.startHandshake();
        return ss;
    }

    /** 兜底：HttpURLConnection（自动使用系统代理与系统网络栈） */
    private static Result getHuc(String url, int connectTimeoutMs, int readTimeoutMs) throws IOException {
        long t0 = System.currentTimeMillis();
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setInstanceFollowRedirects(true);
        conn.setConnectTimeout(connectTimeoutMs * 2);
        conn.setReadTimeout(readTimeoutMs);
        conn.setRequestProperty("User-Agent", "StockDB/1.2 (Android)");
        conn.setRequestProperty("Accept", "application/json,text/plain,*/*");
        conn.setRequestProperty("Accept-Encoding", "identity");
        int code = conn.getResponseCode();
        InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
        Result r = new Result();
        r.code = code;
        r.finalUrl = conn.getURL() == null ? url : conn.getURL().toString();
        r.remoteIp = "HttpURLConnection";
        r.bytes = conn.getContentLengthLong();
        r.ms = System.currentTimeMillis() - t0;
        r.body = is == null ? new java.io.ByteArrayInputStream(new byte[0]) : is;
        r.socket = null;
        r.huc = conn;
        return r;
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream(128);
        int c;
        while ((c = in.read()) != -1) {
            if (c == '\n') break;
            if (c != '\r') bos.write(c);
            if (bos.size() > MAX_HEADER) throw new IOException("响应头过大");
        }
        if (c == -1 && bos.size() == 0) return null;
        return new String(bos.toByteArray(), StandardCharsets.ISO_8859_1);
    }

    /** Transfer-Encoding: chunked */
    private static class ChunkedInputStream extends InputStream {
        private final InputStream in;
        private long remaining = 0;
        private boolean eof = false;

        ChunkedInputStream(InputStream in) {
            this.in = in;
        }

        private boolean next() throws IOException {
            if (eof) return false;
            String line = readLine(in);
            if (line == null) {
                eof = true;
                return false;
            }
            line = line.trim();
            int semi = line.indexOf(';');
            if (semi >= 0) line = line.substring(0, semi);
            long size;
            try {
                size = Long.parseLong(line.trim(), 16);
            } catch (Exception e) {
                eof = true;
                return false;
            }
            if (size <= 0) {
                readLine(in);
                eof = true;
                return false;
            }
            remaining = size;
            return true;
        }

        @Override
        public int read() throws IOException {
            if (remaining == 0 && !next()) return -1;
            int b = in.read();
            if (b == -1) {
                eof = true;
                return -1;
            }
            remaining--;
            if (remaining == 0) readLine(in);
            return b;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            if (len == 0) return 0;
            if (remaining == 0 && !next()) return -1;
            int n = in.read(b, off, (int) Math.min(len, remaining));
            if (n == -1) {
                eof = true;
                return -1;
            }
            remaining -= n;
            if (remaining == 0) readLine(in);
            return n;
        }
    }

    /** Content-Length 限长 */
    private static class BoundedInputStream extends InputStream {
        private final InputStream in;
        private long remaining;

        BoundedInputStream(InputStream in, long len) {
            this.in = in;
            this.remaining = len;
        }

        @Override
        public int read() throws IOException {
            if (remaining <= 0) return -1;
            int b = in.read();
            if (b == -1) return -1;
            remaining--;
            return b;
        }

        @Override
        public int read(byte[] b, int off, int len) throws IOException {
            if (len == 0 || remaining <= 0) return -1;
            int n = in.read(b, off, (int) Math.min(len, remaining));
            if (n == -1) return -1;
            remaining -= n;
            return n;
        }
    }
}
