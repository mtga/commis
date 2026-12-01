#!/usr/bin/env python3
"""Строит компактный индекс операций из spec/openapi.json → spec/index.md.

Одна строка на операцию: operationId | METHOD path | summary. Модель читает индекс, а не спеку.

  python tools/spec_index.py                 # весь индекс в файл + сводка в stdout
  python tools/spec_index.py --tags          # только список тегов с количеством операций
  python tools/spec_index.py --tag Orders    # операции одного тега (в stdout)
  python tools/spec_index.py --grep order    # поиск по operationId/пути/summary (в stdout)
"""
from __future__ import annotations

import argparse
import sys
import re
from collections import defaultdict

import hlib


def one_line(s: str | None, n: int = 100) -> str:
    s = re.sub(r"\s+", " ", (s or "")).strip().replace("|", "/")
    return s if len(s) <= n else s[: n - 1] + "…"


def collect(spec: dict):
    rows = []
    for oid, m, p, op, _ in hlib.iter_ops(spec):
        tags = op.get("tags") or ["(без тега)"]
        summary = op.get("summary") or op.get("description") or ""
        flag = " [deprecated]" if op.get("deprecated") else ""
        rows.append({"id": oid, "m": m, "p": p, "tags": tags, "s": one_line(summary) + flag})
    return rows


def fmt(r) -> str:
    return f"- `{r['id']}` | {r['m']} {r['p']} | {r['s']}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task")
    ap.add_argument("--tags", action="store_true", help="показать теги")
    ap.add_argument("--tag", action="append", help="фильтр по тегу (можно несколько)")
    ap.add_argument("--grep", help="регистронезависимый поиск")
    args = ap.parse_args()

    cfg = hlib.load_config()
    tdir = hlib.task_dir(cfg, args.task)
    spec = hlib.load_spec(tdir)
    rows = collect(spec)

    by_tag: dict[str, list] = defaultdict(list)
    for r in rows:
        for t in r["tags"]:
            by_tag[t].append(r)

    if args.tags:
        for t, rs in sorted(by_tag.items()):
            print(f"{t}: {len(rs)}")
        return

    if args.tag or args.grep:
        sel = rows
        if args.tag:
            want = {t.lower() for t in args.tag}
            sel = [r for r in sel if any(t.lower() in want for t in r["tags"])]
        if args.grep:
            rx = re.compile(re.escape(args.grep), re.I)
            sel = [r for r in sel if rx.search(r["id"]) or rx.search(r["p"]) or rx.search(r["s"])]
        for r in sel:
            print(fmt(r))
        print(f"\nнайдено: {len(sel)}")
        return

    info = spec.get("info") or {}
    out = [
        "# Индекс операций",
        "",
        f"- API: {info.get('title', '?')}",
        f"- Версия (info.version): {info.get('version', '?')}",
        f"- Формат: {'Swagger 2.0' if hlib.is_v2(spec) else 'OpenAPI ' + str(spec.get('openapi', '?'))}",
        f"- Операций: {len(rows)}, тегов: {len(by_tag)}",
        "",
    ]
    for t, rs in sorted(by_tag.items()):
        out.append(f"## {t} ({len(rs)})")
        out.extend(fmt(r) for r in rs)
        out.append("")
    path = tdir / "spec" / "index.md"
    path.write_text("\n".join(out), encoding="utf-8")

    print(f"индекс записан: {path.relative_to(cfg['_root'])}")
    print(f"API: {info.get('title', '?')} v{info.get('version', '?')}, операций: {len(rows)}")
    print("теги: " + ", ".join(f"{t} ({len(rs)})" for t, rs in sorted(by_tag.items())))
    if len(rows) > 300:
        print("индекс большой: читайте его по тегам (--tag) или через --grep, а не целиком")


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # вывод обрезан через | head — это нормально
        sys.exit(0)
