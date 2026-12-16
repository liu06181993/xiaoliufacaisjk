#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 配置加载（只读）。

铁律：本模块**只读** config/scoring.json，绝不写入。run_daily.py 里没有任何写权重的路径。
权重快照在入库时由 ingest 复制到 rec_runs.weights_json，原始文件永远不被改写。
"""
import hashlib
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = ROOT / "config" / "scoring.json"

DIMS = ("industry_trend", "policy_catalyst", "company_linkage",
        "price_volume", "capital_attention", "valuation_risk")


class ConfigError(RuntimeError):
    pass


def _sum_check(weights, where):
    total = sum(weights)
    if abs(total - 1.0) > 1e-6:
        raise ConfigError("%s 权重之和 = %.6f，必须等于 1.0（不做自动归一）" % (where, total))


def load(path=None):
    """读配置并校验。返回 dict（含 _hash / _path / _weights）。"""
    p = pathlib.Path(path) if path else CONFIG_PATH
    if not p.exists():
        raise ConfigError("找不到评分配置：%s" % p)
    raw = p.read_bytes()
    cfg = json.loads(raw.decode("utf-8"))
    cfg["_path"] = str(p)
    cfg["_hash"] = hashlib.sha256(raw).hexdigest()[:12]
    dims = cfg.get("dimensions") or {}
    missing = [d for d in DIMS if d not in dims]
    if missing:
        raise ConfigError("配置缺少维度：%s" % "、".join(missing))
    _sum_check([float(dims[d]["weight"]) for d in DIMS], "维度")
    for d in DIMS:
        for key in ("sub", "sub_concept"):
            sub = dims[d].get(key)
            if not sub:
                raise ConfigError("维度 %s 缺少 %s" % (d, key))
            _sum_check([float(v["weight"]) for v in sub.values()], "%s.%s" % (d, key))
    if not cfg.get("scoring_version"):
        raise ConfigError("配置缺少 scoring_version")
    cfg["_weights"] = {d: float(dims[d]["weight"]) for d in DIMS}
    return cfg


def weights_snapshot(cfg):
    """入库用的权重快照：维度权重 + 各子指标权重，原样复制，不做任何加工。"""
    out = {"dimensions": {}, "scoring_version": cfg["scoring_version"],
           "weights_status": cfg.get("weights_status", ""),
           "config_hash": cfg["_hash"], "config_path": cfg["_path"]}
    for d in DIMS:
        node = cfg["dimensions"][d]
        out["dimensions"][d] = {
            "label": node.get("label", d),
            "weight": float(node["weight"]),
            "sub": {k: float(v["weight"]) for k, v in node["sub"].items()},
            "sub_concept": {k: float(v["weight"]) for k, v in node["sub_concept"].items()},
        }
    return out


def sub_weights(cfg, dim, kind):
    """按标的类型取子指标权重：stock 用 sub，concept/sector 用 sub_concept。"""
    node = cfg["dimensions"][dim]
    key = "sub" if kind == "stock" else "sub_concept"
    return {k: float(v["weight"]) for k, v in node[key].items()}
