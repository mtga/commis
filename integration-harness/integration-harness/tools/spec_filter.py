#!/usr/bin/env python3
"""Урезанная спека: только выбранные операции + все схемы, на которые они ссылаются.

Результат — валидный OpenAPI/Swagger для openapi-generator (клиент и DTO без участия LLM).

  python tools/spec_filter.py --from-selected            # операции из 04-selected.md
  python tools/spec_filter.py createOrder getOrder       # явный список
  python tools/spec_filter.py --from-selected -o out.json
"""
from __future__ import annotations

import argparse
import sys
import copy
import json
import re
from pathlib import Path

import hlib

SEL_RX = re.compile(r"^\|\s*(Q\d+)\s*\|\s*`?([A-Za-z0-9_.\-]+|—|-)`?\s*\|", re.M)


def selected_ops(tdir) -> list[str]:
    p = tdir / "04-selected.md"
    if not p.exists():
        hlib.die("нет 04-selected.md")
    ops = []
    for _, op in SEL_RX.findall(p.read_text(encoding="utf-8")):
        if op not in ("—", "-") and op not in ops:
            ops.append(op)
    return ops


def collect_refs(obj, out: set):
    if isinstance(obj, dict):
        if isinstance(obj.get("$ref"), str):
            out.add(obj["$ref"])
        for v in obj.values():
            collect_refs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_refs(v, out)


def set_pointer(dst: dict, ref: str, value) -> None:
    parts = [p.replace("~1", "/").replace("~0", "~") for p in ref[2:].split("/")]
    node = dst
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    node[parts[-1]] = value


def filter_spec(spec: dict, op_ids: list[str]) -> tuple[dict, list[str]]:
    out = {k: copy.deepcopy(v) for k, v in spec.items()
           if k not in ("paths", "components", "definitions", "parameters", "responses", "tags")}
    out["paths"] = {}
    missing, used_tags = [], set()
    for oid in op_ids:
        found = hlib.find_op(spec, oid)
        if not found:
            missing.append(oid)
            continue
        _, method, path, op, item = found
        pi = out["paths"].setdefault(path, {})
        if "parameters" in item:
            pi["parameters"] = copy.deepcopy(item["parameters"])
        pi[method.lower()] = copy.deepcopy(op)
        used_tags.update(op.get("tags") or [])
    if spec.get("tags"):
        out["tags"] = [t for t in spec["tags"] if t.get("name") in used_tags]

    # транзитивное замыкание $ref
    pending: set[str] = set()
    collect_refs(out["paths"], pending)
    done: set[str] = set()
    # securitySchemes нужны всегда, если есть
    if spec.get("components", {}).get("securitySchemes"):
        out.setdefault("components", {})["securitySchemes"] = copy.deepcopy(spec["components"]["securitySchemes"])
    if spec.get("securityDefinitions"):
        out["securityDefinitions"] = copy.deepcopy(spec["securityDefinitions"])
    while pending:
        ref = pending.pop()
        if ref in done or not ref.startswith("#/"):
            continue
        done.add(ref)
        target = hlib.resolve_ref(spec, ref)
        if target is None:
            continue
        set_pointer(out, ref, copy.deepcopy(target))
        nested: set[str] = set()
        collect_refs(target, nested)
        pending |= nested - done
    return out, missing


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ops", nargs="*")
    ap.add_argument("--task")
    ap.add_argument("--from-selected", action="store_true")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()

    cfg = hlib.load_config()
    tdir = hlib.task_dir(cfg, args.task)
    spec = hlib.load_spec(tdir)
    ops = list(args.ops) + (selected_ops(tdir) if args.from_selected else [])
    if not ops:
        hlib.die("не указаны операции")
    sub, missing = filter_spec(spec, ops)
    out = Path(args.out) if args.out else tdir / "spec" / "subset.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(sub, ensure_ascii=False, indent=2), encoding="utf-8")
    n_ops = sum(1 for _ in hlib.iter_ops(sub))
    print(f"урезанная спека: {out} (операций: {n_ops})")
    if missing:
        print("НЕ НАЙДЕНЫ в спеке: " + ", ".join(missing))
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # вывод обрезан через | head — это нормально
        sys.exit(0)
