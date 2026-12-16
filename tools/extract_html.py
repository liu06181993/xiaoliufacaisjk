#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把抓取的 HTML 原文解析为纯文本 + 结构化元数据，保存到 ingest/raw/*.txt / *.meta.json

用法:
    python3 tools/extract_html.py ingest/raw/7271.html
    python3 tools/extract_html.py ingest/raw/*.html
"""
import html
import json
import pathlib
import re
import sys


def _clean(s):
    s = re.sub(r'<script[\s\S]*?</script>', ' ', s)
    s = re.sub(r'<style[\s\S]*?</style>', ' ', s)
    s = re.sub(r'<br\s*/?>', '\n', s)
    s = re.sub(r'</(p|div|h1|h2|h3|h4|li|tr|blockquote)>', '\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s)
    s = s.replace('\u00a0', ' ').replace('\u200b', '')
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r'\n\s*\n\s*\n+', '\n\n', s)
    lines = [ln.strip() for ln in s.split('\n')]
    return '\n'.join(ln for ln in lines).strip()


def _meta_from_ld(s):
    m = re.search(r'<script[^>]*type="application/ld\+json"[^>]*>([\s\S]*?)</script>', s)
    if not m:
        return {}
    raw = m.group(1)
    try:
        data = json.loads(raw)
    except Exception:
        try:
            data = json.loads(raw.replace('\n', ' '))
        except Exception:
            return {}
    if isinstance(data, list):
        data = data[0] if data else {}
    return data if isinstance(data, dict) else {}


def _strip_chrome(body, title):
    """去掉正文开头混入的页面框架行：重复标题 / 作者 / 相对时间。"""
    rel = re.compile(r'^\d+\s*(周|天|小时|分钟|秒)前$')
    lines = body.split('\n')
    i, dropped = 0, 0
    while i < len(lines) and dropped < 4:
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s == title or s == 'hi189' or rel.match(s):
            i += 1
            dropped += 1
            continue
        break
    return '\n'.join(lines[i:]).strip()


def parse(path):
    path = pathlib.Path(path)
    s = path.read_text('utf-8', errors='ignore')
    ld = _meta_from_ld(s)
    h1 = re.search(r'<h1[^>]*>([\s\S]*?)</h1>', s)
    title = _clean(h1.group(1)) if h1 else (ld.get('headline') or path.stem)
    body_m = re.search(r'<div[^>]*class="amp-wp-article-content"[^>]*>([\s\S]*?)</div>\s*<div', s)
    if not body_m:
        art = re.search(r'<article[\s\S]*?</article>', s)
        body_html = art.group(0) if art else s
    else:
        body_html = body_m.group(1)
    body = _strip_chrome(_clean(body_html), title)
    meta = {
        'file': str(path),
        'url': (ld.get('mainEntityOfPage') or '').strip() or None,
        'title': title,
        'headline': ld.get('headline'),
        'author': (ld.get('author') or {}).get('name') if isinstance(ld.get('author'), dict) else None,
        'publisher': (ld.get('publisher') or {}).get('name') if isinstance(ld.get('publisher'), dict) else None,
        'datePublished': ld.get('datePublished'),
        'dateModified': ld.get('dateModified'),
        'body_chars': len(body),
        'body_lines': body.count('\n') + 1 if body else 0,
    }
    return meta, body


def main():
    files = sys.argv[1:]
    if not files:
        print(__doc__)
        return 1
    for f in files:
        p = pathlib.Path(f)
        meta, body = parse(p)
        out_txt = p.with_suffix('.txt')
        out_meta = p.with_suffix('.meta.json')
        header = (
            '标题: %s\n来源站点: %s\n作者: %s\n发布时间: %s\n修改时间: %s\n原文地址: %s\n抓取文件: %s\n正文长度: %s 字符\n%s\n'
            % (meta['title'], meta.get('publisher'), meta.get('author'), meta.get('datePublished'),
               meta.get('dateModified'), meta.get('url'), meta['file'], meta['body_chars'], '=' * 60)
        )
        out_txt.write_text(header + body, 'utf-8')
        out_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), 'utf-8')
        print('%s  title=%s  published=%s  chars=%s' % (p.name, meta['title'], meta.get('datePublished'), meta['body_chars']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
