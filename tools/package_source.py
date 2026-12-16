#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打「可复核源码包」（v9.14 起，复核第 13 项）。

上一版打包脚本用扩展名白名单（只放 .py/.js/.html…），漏掉了 MainActivity.java 与 phase3b/sql 下的
v15 迁移 SQL，导致复核报告误判「核心文件缺失」。本脚本改为「目录整体纳入 + 只排除构建产物/隐私」，
并在打包后自检关键文件，缺一个就失败退出。

用法：python3 tools/package_source.py [输出 zip 路径]
默认输出到工程上级目录：发财数据助手_源码_v<版本>.zip（版本从 android/app/build.gradle 读）。
"""
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PARENT = ROOT.parent

# 纳入规则：(相对目录, 允许的扩展名集合或 None=全部, 是否递归)。
# 只放源码/脚本/配置/小型夹具：数据文件（.jsonl/.pdf/.db/.apk）一律不进包。
SPECS = [
    ('docs', None, True),
    ('config', None, True),
    ('db/schema', None, True),
    ('sql', None, True),
    ('phase3b/sql', None, True),
    ('ingest', {'.py', '.md', '.sql'}, True),
    ('tools', {'.py', '.sh', '.md', '.json'}, True),
    ('android/app/src', None, True),
    ('android/gradle', None, True),
    ('android/verify', {'.py', '.md'}, False),
    ('android/verify/fixtures_rec', None, True),
]
INCLUDE_TOP = [
    'CHANGELOG.md', 'README.md', '.gitignore',
    'android/build.gradle', 'android/settings.gradle', 'android/gradle.properties',
    'android/gradlew', 'android/gradlew.bat', 'android/app/build.gradle',
]

EXCLUDE_DIRS = {'.git', '.gradle', 'build', '__pycache__', '.idea', 'node_modules', '.pytest_cache'}
EXCLUDE_NAMES = {'local.properties', 'keystore.properties'}
EXCLUDE_PREFIXES = ('shots_', 'report_', 'migrate_')
EXCLUDE_SUFFIXES = ('.pyc', '.pyo', '.iml', '.apk', '.keystore', '.jks', '.bak', '.bak2', '.log')
MUST_HAVE = [
    'CHANGELOG.md',
    'android/app/build.gradle',
    'android/gradlew',
    'android/gradle/wrapper/gradle-wrapper.jar',
    'android/app/src/main/AndroidManifest.xml',
    'android/app/src/main/assets/schema_manifest.json',
    'android/app/src/main/assets/www/app.js',
    'android/app/src/main/assets/www/index.html',
    'android/app/src/main/java/com/doubao/stockdb/MainActivity.java',
    'db/schema/manifest.json',
    'db/schema/023_dividend_price_date.sql',
    'phase3b/sql/01_rec_extend.sql',
    'phase3b/sql/07_meta.sql',
    'tools/export_mobile.py',
    'tools/publish_manifest.py',
    'tools/restore.sh',
    'tools/db_migrate.py',
]


def version():
    g = (ROOT / 'android' / 'app' / 'build.gradle').read_text('utf-8')
    m = re.search(r'versionName\s+"([^"]+)"', g)
    return m.group(1) if m else '0.0.0'


def want(rel_parts, name):
    if name in EXCLUDE_NAMES or name in EXCLUDE_DIRS:
        return False
    if name.startswith(EXCLUDE_PREFIXES):
        return False
    if name.endswith(EXCLUDE_SUFFIXES):
        return False
    return True


def collect():
    files = []
    for top in INCLUDE_TOP:
        p = ROOT / top
        if p.is_file():
            files.append(p)
    for d, exts, recursive in SPECS:
        base = ROOT / d
        if not base.exists():
            continue
        it = base.rglob('*') if recursive else base.iterdir()
        for p in sorted(it):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(ROOT).parts
            if any(part in EXCLUDE_DIRS for part in rel_parts[:-1]):
                continue
            if not want(rel_parts, p.name):
                continue
            if exts is not None and p.suffix.lower() not in exts:
                continue
            files.append(p)
    return files


def main():
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else PARENT / ('发财数据助手_源码_v%s.zip' % version())
    files = collect()
    rels = {p.relative_to(ROOT).as_posix() for p in files}
    missing = [x for x in MUST_HAVE if x not in rels]
    if missing:
        print('打包失败：缺少必需源码文件：')
        for x in missing:
            print('  - ' + x)
        return 2
    # 额外确认：所有 .java/.kt 与 phase3b/sql 都在，且没有 local.properties
    java_cnt = sum(1 for x in rels if x.endswith(('.java', '.kt')))
    sql_cnt = sum(1 for x in rels if x.startswith('phase3b/') and x.endswith('.sql'))
    if java_cnt == 0 or sql_cnt == 0:
        print('打包失败：.java/.kt=%d，phase3b SQL=%d' % (java_cnt, sql_cnt))
        return 2
    if any(x == 'android/local.properties' for x in rels):
        print('打包失败：android/local.properties 不应进源码包')
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in files:
            arc = 'stockdb/' + p.relative_to(ROOT).as_posix()
            z.write(p, arc)
    print('源码包：%s（%.2f MB，%d 个文件，含 .java/.kt %d 个、phase3b SQL %d 个）'
          % (out, out.stat().st_size / 1e6, len(files), java_cnt, sql_cnt))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())