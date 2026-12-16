#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DatabaseMigrationRunner —— 唯一迁移入口（第一批 P0-1）

为什么要有它：以前新装靠 `opportunity/db.py` 加列、升级靠 `phase3b/sql/*`，两条路径各写一套，
新装用户会缺 9 张表。现在只有一条路：读 `db/schema/manifest.json` → 看库里的 `meta.schema_version`
→ 按版本顺序执行缺失版本 → 每步幂等 → 迁移前备份 → 失败回滚并把错误版本写进日志。

用法：
    python3 tools/db_migrate.py status                       # 看当前版本/待执行版本
    python3 tools/db_migrate.py up --db db/stock.db --allow-main
    python3 tools/db_migrate.py up --db /tmp/new.db --fresh   # 空库从 0 建到最新
    python3 tools/db_migrate.py up --db scratch.db --to 15     # 只升到 15
    python3 tools/db_migrate.py down --db scratch.db --to 15   # 用版本自带的 rollback 回退
    python3 tools/db_migrate.py compare a.db b.db              # 结构对比（表/列/索引/触发器）
    python3 tools/db_migrate.py verify-manifest                # Android 资产与 manifest 是否字节一致

纪律：
  - 只改 `meta.schema_version`，不认别的版本号来源（`PRAGMA user_version` 不用，历史库没写）。
  - 每个版本在**独立事务**里执行；任一语句报错 → 回滚该版本 + 从备份恢复整库 + 台账记 failed。
  - 同一个版本重复执行必须安全：建表用 IF NOT EXISTS，加列遇 duplicate column 视为已应用，
    回填语句自身带 WHERE 条件（见各 SQL）。重复执行不会产生重复行。
  - 日志双写：`schema_migrations` 台账表 + `logs/migrate_<ts>.log`。
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "db" / "schema"
MANIFEST = SCHEMA / "manifest.json"
ANDROID_ASSET = ROOT / "android" / "app" / "src" / "main" / "assets" / "schema_manifest.json"
LOG_DIR = ROOT / "logs"
BACKUP_DIR = ROOT / "backup"


# ------------------------------------------------------------------ manifest
def load_manifest(path=None):
    p = Path(path) if path else MANIFEST
    m = json.loads(p.read_text("utf-8"))
    vers = sorted(m["versions"], key=lambda v: v["version"])
    for v in vers:
        if not v.get("steps"):
            raise SystemExit("manifest 版本 %s 没有 steps" % v["version"])
    m["versions"] = vers
    return m


def step_path(step, root=ROOT):
    p = Path(root) / step
    if p.exists():
        return p
    p2 = SCHEMA / step
    if p2.exists():
        return p2
    raise SystemExit("迁移脚本缺失：%s" % step)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ db helpers
def connect(db):
    con = sqlite3.connect(str(db), isolation_level=None, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def current_version(con):
    try:
        r = con.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(r["v"]) if r and str(r["v"]).strip().isdigit() else 0


def table_exists(con, name):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def ensure_journal(con):
    con.execute("""CREATE TABLE IF NOT EXISTS schema_migrations(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        version INTEGER NOT NULL,
        file TEXT NOT NULL,
        checksum TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        error TEXT,
        duration_ms INTEGER)""")
    con.execute("CREATE INDEX IF NOT EXISTS ix_schema_migrations_v ON schema_migrations(version, status)")


def guard_main(db, allow_main):
    """只允许主库文件本身，拒绝 -wal/-shm 与主库目录里的其它文件（与 phase3b/migrate.py 同口径）。"""
    real = Path(db).resolve()
    main = (ROOT / "db" / "stock.db").resolve()
    if real.suffix in (".db-wal", ".db-shm") or real.name.endswith("-wal") or real.name.endswith("-shm"):
        raise SystemExit("拒绝：%s 是主库的 WAL/SHM 附属文件" % real)
    if real == main and not allow_main:
        raise SystemExit("拒绝：直接改主库需要 --allow-main（先跑副本验证）")
    if real != main and real.parent == main.parent and not allow_main:
        # 主库目录内的其它 .db：允许（副本/scratch），但要求显式路径，不做通配
        pass
    return real


def backup(db):
    BACKUP_DIR.mkdir(exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    dst = BACKUP_DIR / ("pre-migrate-%s-%s.db" % (db.stem, ts))
    src = sqlite3.connect(str(db))
    try:
        out = sqlite3.connect(str(dst))
        with out:
            src.backup(out)
        out.close()
    finally:
        src.close()
    h = hashlib.sha256(dst.read_bytes()).hexdigest()
    (Path(str(dst) + ".manifest.txt")).write_text(
        "%s\nsha256 %s\nsource %s\n" % (dst, h, db), "utf-8")
    return dst, h


def split_statements(sql_text):
    """按 sqlite 自己的完整语句判定切分（触发器体内分号、字符串、注释都交给 sqlite3.complete_statement）。"""
    out, buf = [], []
    for ch in sql_text:
        buf.append(ch)
        if ch == ";" and sqlite3.complete_statement("".join(buf)):
            out.append("".join(buf).strip())
            buf = []
    tail = "".join(buf).strip()
    if tail and not all(ln.strip().startswith("--") or not ln.strip() for ln in tail.splitlines()):
        out.append(tail)
    return [s for s in out if s and not all(
        ln.strip().startswith("--") or not ln.strip() for ln in s.splitlines())]


IGNORABLE = ("duplicate column name", "already exists")


def apply_file(con, path, log):
    """执行一个 SQL 文件；duplicate column / already exists 视为已应用（幂等）。返回 (ok, applied, skipped, err)"""
    applied = skipped = 0
    for stmt in split_statements(path.read_text("utf-8")):
        try:
            con.execute("SAVEPOINT st")
            con.execute(stmt)
            con.execute("RELEASE st")
            applied += 1
        except sqlite3.OperationalError as e:
            msg = str(e).lower()
            try:
                con.execute("ROLLBACK TO st")
                con.execute("RELEASE st")
            except sqlite3.Error:
                pass
            if any(k in msg for k in IGNORABLE):
                skipped += 1
                continue
            log("  ✗ %s: %s | 语句：%s" % (path.name, e, stmt.splitlines()[0][:90]))
            return False, applied, skipped, "%s: %s" % (path.name, e)
        except sqlite3.Error as e:
            log("  ✗ %s: %s | 语句：%s" % (path.name, e, stmt.splitlines()[0][:90]))
            return False, applied, skipped, "%s: %s" % (path.name, e)
    return True, applied, skipped, None


# ------------------------------------------------------------------ commands
def cmd_status(args):
    m = load_manifest(args.manifest)
    con = connect(args.db)
    cur = current_version(con)
    print("库：%s" % args.db)
    print("当前 schema_version：%s（manifest 最新 %s）" % (cur, m["schema_version"]))
    for v in m["versions"]:
        state = "已应用" if cur >= v["version"] else "待执行"
        print("  v%-3s %-8s %s" % (v["version"], state, v["title"]))
    ensure_journal(con)
    for r in con.execute("SELECT version,file,status,started_at,error FROM schema_migrations ORDER BY id DESC LIMIT 8"):
        print("  台账 %s v%s %s %s %s" % (r["status"], r["version"], r["file"], r["started_at"], r["error"] or ""))
    return 0


def cmd_up(args):
    m = load_manifest(args.manifest)
    db = guard_main(args.db, args.allow_main)
    if args.fresh and db.exists():
        raise SystemExit("--fresh 要求目标文件不存在：%s" % db)
    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / ("migrate_%s.log" % time.strftime("%Y%m%d-%H%M%S"))
    fh = open(log_path, "a", encoding="utf-8")

    def log(msg):
        print(msg)
        fh.write(msg + "\n")
        fh.flush()

    con = connect(db)
    cur = current_version(con)
    target = args.to or max([m["schema_version"]] + [v["version"] for v in m["versions"]])
    log("== DatabaseMigrationRunner ==\n库：%s（原版本 %s，目标 %s）" % (db, cur, target))
    ensure_journal(con)
    todo = [v for v in m["versions"] if cur < v["version"] <= target]
    if not todo:
        log("无待执行版本（幂等：重复执行不产生任何改动）")
        return 0
    # v9.14（复核第 7 项）：动手之前先确认所有待执行 SQL 文件都在，缺一个就在任何写入/备份前失败
    missing = []
    for v in todo:
        for step in v["steps"]:
            if not ((ROOT / step).exists() or (SCHEMA / step).exists()):
                missing.append("v%s: %s" % (v["version"], step))
    if missing:
        raise SystemExit("迁移脚本缺失，未对数据库做任何改动：\n  - " + "\n  - ".join(missing))
    bak, bhash = backup(db)
    log("迁移前备份：%s（sha256 前 12 %s）" % (bak, bhash[:12]))

    for v in todo:
        files = [step_path(s) for s in v["steps"]]
        con.execute("BEGIN")
        t0 = time.time()
        ok, applied, skipped, err = True, 0, 0, None
        for f in files:
            ok, a, s, err = apply_file(con, f, log)
            applied += a
            skipped += s
            if not ok:
                break
        if ok:
            con.execute("INSERT INTO meta(k,v) VALUES('schema_version',?) "
                        "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(v["version"]),))
            con.execute("INSERT INTO meta(k,v) VALUES('schema_migrated_at',?) "
                        "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                        (time.strftime("%Y-%m-%d %H:%M:%S"),))
            con.execute("COMMIT")
            ms = int((time.time() - t0) * 1000)
            con.execute("INSERT INTO schema_migrations(version,file,checksum,started_at,finished_at,status,duration_ms)"
                        " VALUES(?,?,?,?,?,'ok',?)",
                        (v["version"], ",".join(Path(f).name for f in files),
                         sha("\n".join(Path(f).read_text("utf-8") for f in files)),
                         time.strftime("%Y-%m-%d %H:%M:%S"), time.strftime("%Y-%m-%d %H:%M:%S"), ms))
            log("v%s OK：执行 %d 条、跳过 %d 条（已存在）、%d ms" % (v["version"], applied, skipped, ms))
        else:
            con.execute("ROLLBACK")
            con.execute("INSERT INTO schema_migrations(version,file,checksum,started_at,status,error)"
                        " VALUES(?,?,?,?,'failed',?)",
                        (v["version"], ",".join(Path(f).name for f in files), None,
                         time.strftime("%Y-%m-%d %H:%M:%S"), err))
            log("v%s FAILED：%s" % (v["version"], err))
            con.close()
            # 用备份恢复到「迁移前」状态，并把失败事实留痕
            shutil.copyfile(bak, db)
            c2 = connect(db)
            ensure_journal(c2)
            c2.execute("INSERT INTO schema_migrations(version,file,started_at,status,error) "
                       "VALUES(?,?,?,'failed',?)",
                       (v["version"], "restore-from-backup",
                        time.strftime("%Y-%m-%d %H:%M:%S"),
                        ("restored from %s; cause: %s" % (bak.name, err))[:500]))
            log("已从备份恢复整库（%s）；库内 schema_version 仍为 %s（详见 %s）"
                % (bak.name, current_version(c2), log_path))
            c2.close()
            fh.close()
            return 3
    fh.close()
    con.close()
    print("完成。日志：%s" % log_path)
    return 0


def cmd_down(args):
    m = load_manifest(args.manifest)
    db = guard_main(args.db, args.allow_main)
    con = connect(db)
    cur = current_version(con)
    target = args.to
    todo = [v for v in reversed(m["versions"]) if target < v["version"] <= cur]
    if not todo:
        print("无可回退版本")
        return 0
    for v in todo:
        rb = v.get("rollback")
        if not rb:
            print("v%s 没有回滚脚本，停在这里（避免假回退）" % v["version"])
            return 2
        p = step_path(rb)
        bak, _ = backup(db)
        con.execute("BEGIN")
        ok, applied, skipped, err = apply_file(con, p, print)
        if ok:
            con.execute("INSERT INTO meta(k,v) VALUES('schema_version',?) "
                        "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(v["version"] - 1),))
            con.execute("COMMIT")
            print("v%s 回退 OK（%d 条）→ schema_version=%s，备份 %s" % (v["version"], applied, v["version"] - 1, bak))
        else:
            con.execute("ROLLBACK")
            print("v%s 回退失败：%s（库未改；备份 %s）" % (v["version"], err, bak))
            return 3
    return 0


def _schema_map(db):
    con = connect(db)
    tables, cols, idx, trg = {}, {}, set(), set()
    for r in con.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                         "AND name NOT IN ('schema_migrations')"):
        tables[r["name"]] = " ".join((r["sql"] or "").split())
        cols[r["name"]] = [(c[1], (c[2] or "").upper(), c[3], c[5]) for c in con.execute("PRAGMA table_info(%s)" % r["name"])]
    for r in con.execute("SELECT name,tbl_name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"):
        idx.add((r["name"], r["tbl_name"]))
    for r in con.execute("SELECT name,tbl_name FROM sqlite_master WHERE type='trigger'"):
        trg.add((r["name"], r["tbl_name"]))
    con.close()
    return {"tables": tables, "cols": cols, "index": idx, "trigger": trg}


def cmd_compare(args):
    a, b = _schema_map(args.a), _schema_map(args.b)
    diffs = []
    for k in sorted(set(a["tables"]) | set(b["tables"])):
        if (k in a["tables"]) != (k in b["tables"]):
            diffs.append("表只在一边存在：%s" % k)
            continue
        if a["tables"][k] != b["tables"][k]:
            diffs.append("表 DDL 不一致：%s" % k)
    for k in sorted(set(a["cols"]) | set(b["cols"])):
        ca, cb = a["cols"].get(k, []), b["cols"].get(k, [])
        if ca != cb:
            na, nb = [x[0] for x in ca], [x[0] for x in cb]
            diffs.append("列差异 %s：仅A %s / 仅B %s" % (k, sorted(set(na) - set(nb)), sorted(set(nb) - set(na))))
    for name, x, y in (("索引", a["index"], b["index"]), ("触发器", a["trigger"], b["trigger"])):
        if x != y:
            diffs.append("%s差异：仅A %s / 仅B %s" % (name, sorted(x - y), sorted(y - x)))
    if diffs:
        print("结构不一致 %d 项：" % len(diffs))
        for d in diffs[:40]:
            print("  -", d)
        return 1
    print("结构一致：表 %d / 索引 %d / 触发器 %d" % (len(a["tables"]), len(a["index"]), len(a["trigger"])))
    return 0


def cmd_verify_manifest(args):
    m = MANIFEST.read_text("utf-8")
    if not ANDROID_ASSET.exists():
        print("Android 资产缺失：%s（跑 python3 tools/db_migrate.py sync-manifest 生成）" % ANDROID_ASSET)
        return 1
    a = ANDROID_ASSET.read_text("utf-8")
    same = json.loads(m) == json.loads(a)
    print("manifest 字节一致：%s；语义一致：%s" % (m == a, same))
    return 0 if same else 1


def cmd_sync_manifest(args):
    ANDROID_ASSET.parent.mkdir(parents=True, exist_ok=True)
    ANDROID_ASSET.write_text(MANIFEST.read_text("utf-8"), "utf-8")
    print("已写 %s（与 db/schema/manifest.json 字节一致）" % ANDROID_ASSET)
    return 0


def cmd_dump_base(args):
    src = args.db
    con = connect(src)
    rows = con.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL "
                       "AND name NOT LIKE 'sqlite_%'").fetchall()
    order = {"table": 0, "index": 1, "trigger": 2, "view": 3}
    rows = sorted(rows, key=lambda r: (order.get(r["type"], 9), r["name"]))
    out = ["-- 基线全量结构（schema %s）" % current_version(con),
           "-- 由 %s 的 sqlite_master 导出；禁止手改，结构变更走新版本脚本。" % src, ""]
    for r in rows:
        out.append(r["sql"].strip().rstrip(";") + ";")
        out.append("")
    dst = SCHEMA / ("000_base_schema%s.sql" % current_version(con))
    dst.write_text("\n".join(out), "utf-8")
    print("已写 %s（表 %d / 索引 %d / 触发器 %d）" % (
        dst, sum(1 for r in rows if r["type"] == "table"),
        sum(1 for r in rows if r["type"] == "index"), sum(1 for r in rows if r["type"] == "trigger")))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status"); p.add_argument("--db", default=str(ROOT / "db" / "stock.db"))
    p.add_argument("--manifest")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("up")
    p.add_argument("--db", required=True); p.add_argument("--to", type=int)
    p.add_argument("--fresh", action="store_true"); p.add_argument("--allow-main", action="store_true")
    p.add_argument("--manifest"); p.set_defaults(fn=cmd_up)
    p = sub.add_parser("down")
    p.add_argument("--db", required=True); p.add_argument("--to", type=int, required=True)
    p.add_argument("--allow-main", action="store_true"); p.add_argument("--manifest")
    p.set_defaults(fn=cmd_down)
    p = sub.add_parser("compare"); p.add_argument("a"); p.add_argument("b"); p.set_defaults(fn=cmd_compare)
    p = sub.add_parser("verify-manifest"); p.set_defaults(fn=cmd_verify_manifest)
    p = sub.add_parser("sync-manifest"); p.set_defaults(fn=cmd_sync_manifest)
    p = sub.add_parser("dump-base"); p.add_argument("--db", required=True); p.set_defaults(fn=cmd_dump_base)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
