#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票模型数据库 · REST API（标准库实现，无第三方依赖）
=====================================================
  GET  /api/v1/health
  GET  /api/v1/search?q=&types=&limit=
  GET  /api/v1/concepts/{关键词}                 概念 → 股票 + 关联依据 + 产业链 + 资料
  GET  /api/v1/stocks/{代码|名称}                个股全量档案
  GET  /api/v1/stocks/{code}/concepts           个股涉及的概念
  GET  /api/v1/concepts/{name}/history          概念关联历史变化
  GET  /api/v1/timeline?code=&concept=&kinds=&since=&until=
  GET  /api/v1/relations/concepts?a=&b=         两个概念之间的关联路径
  GET  /api/v1/relations/stocks?code=           上下游 / 竞争 / 合作 / 持股
  GET  /api/v1/changes?since=&entity=&limit=    时间段内新增关联与变更
  GET  /api/v1/sources/{id}                     来源与证据
  GET  /api/v1/snapshot                         App 同步快照
  POST /api/v1/ingest                           AI 写入（批次 JSON）
  POST /api/v1/review                           人工审核 / 修正

启动：python3 tools/api.py --port 8765 [--token SECRET]
鉴权：设置 --token 后，写接口与读接口都需 Authorization: Bearer <token>
"""
import argparse
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stockdb as db  # noqa: E402

TOKEN = ""


def _j(handler, code, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
    handler.end_headers()
    handler.wfile.write(body)


def _err(handler, code, msg):
    _j(handler, code, {"ok": False, "error": msg})


class Handler(BaseHTTPRequestHandler):
    server_version = "StockDB/1.0"

    def log_message(self, fmt, *args):  # 静音访问日志
        if os.environ.get("STOCKDB_VERBOSE"):
            super().log_message(fmt, *args)

    def _auth(self):
        if not TOKEN:
            return True
        h = self.headers.get("Authorization", "")
        return h == f"Bearer {TOKEN}"

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.end_headers()

    # ------------------------------------------------------------ GET
    def do_GET(self):
        if not self._auth():
            return _err(self, 401, "未授权")
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        con = db.connect()
        try:
            if path == "/api/v1/health":
                return _j(self, 200, {"ok": True, "schema": db.SCHEMA_VERSION,
                                      "db": db.DB_PATH})
            if path == "/api/v1/snapshot":
                return _j(self, 200, db.build_snapshot(con))
            if path == "/api/v1/search":
                kw = q.get("q", "").strip()
                if not kw:
                    return _err(self, 400, "缺少 q")
                types = [t for t in (q.get("types") or "").split(",") if t]
                res = db.search(con, kw, types or None, int(q.get("limit") or 40))
                return _j(self, 200, {"ok": True, "q": kw, "result": res})
            if path.startswith("/api/v1/concepts/"):
                rest = path[len("/api/v1/concepts/"):]
                if rest.endswith("/history"):
                    name = rest[:-len("/history")]
                    res = db.query_concept(con, name)
                    if not res:
                        return _err(self, 404, "概念不存在")
                    return _j(self, 200, {"ok": True, "history": res["history"]})
                res = db.query_concept(con, rest)
                if not res:
                    return _err(self, 404, "概念不存在")
                return _j(self, 200, {"ok": True, **res})
            if path.startswith("/api/v1/stocks/"):
                rest = path[len("/api/v1/stocks/"):]
                if rest.endswith("/concepts"):
                    code = rest[:-len("/concepts")]
                    res = db.query_stock(con, code)
                    if not res:
                        return _err(self, 404, "股票不存在")
                    return _j(self, 200, {"ok": True, "code": res["stock"]["code"],
                                          "concepts": res["concepts"]})
                res = db.query_stock(con, rest)
                if not res:
                    return _err(self, 404, "股票不存在")
                return _j(self, 200, {"ok": True, **res})
            if path == "/api/v1/timeline":
                code = q.get("code")
                cid = None
                if q.get("concept"):
                    row = con.execute("SELECT id FROM concepts WHERE name LIKE ?",
                                      (f"%{q['concept']}%",)).fetchone()
                    cid = row[0] if row else -1
                if not code and cid is None:
                    return _err(self, 400, "需要 code 或 concept")
                kinds = [k for k in (q.get("kinds") or "").split(",") if k]
                res = db.timeline(con, code=db.stock_code(con, code) if code else None, cid=cid,
                                  kinds=kinds or None, since=q.get("since"), until=q.get("until"),
                                  limit=int(q.get("limit") or 200))
                return _j(self, 200, {"ok": True, "items": res})
            if path == "/api/v1/relations/concepts":
                a, b = q.get("a"), q.get("b")
                if not a or not b:
                    return _err(self, 400, "需要 a 与 b")
                ra = con.execute("SELECT id,name FROM concepts WHERE name LIKE ?", (f"%{a}%",)).fetchone()
                rb = con.execute("SELECT id,name FROM concepts WHERE name LIKE ?", (f"%{b}%",)).fetchone()
                if not ra or not rb:
                    return _err(self, 404, "概念不存在")
                direct = db._rows(con, "SELECT * FROM concept_relations WHERE (cid_a=? AND cid_b=?)"
                                       " OR (cid_a=? AND cid_b=?)", ra[0], rb[0], rb[0], ra[0])
                shared = db._rows(con,
                    "SELECT sc.cid, c.name AS concept_name, COUNT(*) AS n FROM stock_concepts sc"
                    " JOIN concepts c ON c.id=sc.cid WHERE sc.is_active=1 AND sc.code IN"
                    " (SELECT code FROM stock_concepts WHERE cid=? AND is_active=1)"
                    " AND sc.code IN (SELECT code FROM stock_concepts WHERE cid=? AND is_active=1)"
                    " AND sc.cid NOT IN (?,?) GROUP BY sc.cid ORDER BY n DESC", ra[0], rb[0], ra[0], rb[0])
                return _j(self, 200, {"ok": True, "a": ra[1], "b": rb[1],
                                      "direct": direct, "shared_concepts": shared})
            if path == "/api/v1/relations/stocks":
                code = db.stock_code(con, q.get("code"))
                if not code:
                    return _err(self, 404, "股票不存在")
                rels = db._rows(con, "SELECT * FROM stock_relations WHERE code_a=? OR code_b=?",
                                code, code)
                chain = db._rows(con, "SELECT * FROM industry_chain WHERE (up_type='stock' AND up_id=?)"
                                     " OR (down_type='stock' AND down_id=?)", code, code)
                return _j(self, 200, {"ok": True, "code": code, "relations": rels, "chain": chain})
            if path == "/api/v1/changes":
                sql = "SELECT * FROM changelog WHERE 1=1"
                p = []
                if q.get("since"):
                    sql += " AND ts >= ?"
                    p.append(q["since"])
                if q.get("entity"):
                    sql += " AND entity_type=?"
                    p.append(q["entity"])
                sql += " ORDER BY id DESC LIMIT ?"
                p.append(int(q.get("limit") or 200))
                links = db._rows(con, "SELECT * FROM stock_concepts WHERE created_at >= ?"
                                      " ORDER BY id DESC LIMIT 200", (q.get("since") or "0000",))
                return _j(self, 200, {"ok": True, "changelog": db._rows(con, sql, *p),
                                      "new_links": links})
            if path.startswith("/api/v1/sources/"):
                sid = path.rsplit("/", 1)[-1]
                row = con.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
                if not row:
                    return _err(self, 404, "来源不存在")
                return _j(self, 200, {"ok": True, "source": dict(row)})
            return _err(self, 404, "未知接口")
        except Exception as e:
            return _err(self, 500, f"服务器错误：{e}")
        finally:
            con.close()

    # ------------------------------------------------------------ POST
    def do_POST(self):
        if not self._auth():
            return _err(self, 401, "未授权")
        u = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return _err(self, 400, "JSON 解析失败")
        con = db.connect()
        try:
            if u.path == "/api/v1/ingest":
                db.init_db(con)
                return _j(self, 200, db.ingest(con, data))
            if u.path == "/api/v1/review":
                db.init_db(con)
                return _j(self, 200, db.apply_ops(con, data.get("ops") or []))
            return _err(self, 404, "未知接口")
        except Exception as e:
            return _err(self, 500, f"服务器错误：{e}")
        finally:
            con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default="")
    a = ap.parse_args()
    global TOKEN
    TOKEN = a.token
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"API 已启动：http://{a.host}:{a.port}/api/v1/health  （鉴权：{'开' if TOKEN else '关'}）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
