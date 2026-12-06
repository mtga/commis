#!/usr/bin/env python3
"""Механическая проверка tasks.md изменения (артефакт tasks схемы de-workflow-with-qa).

Проверяет то, что не требует понимания смысла, — чтобы ревьюер занимался
только смыслом и нарезкой:
  - задачи в формате `- [ ] N.M ...` под группами `## N. ...`;
  - ссылки `(design: D-N[, D-M])` ведут на существующие блоки design.md;
  - каждый блок D-N из design.md закрыт хотя бы одной задачей;
  - задачи реализации и тестов имеют ссылку, прогон и коммит — нет;
  - группа заканчивается коммитом (нет прогона — предупреждение);
  - нет ссылок на номера строк design.md и задач на openspec/.

Использование:
  python3 check_tasks.py <name> --changes-dir <planningHome.changesDir>

Вывод — JSON {"ok", "errors", "warnings"}; код возврата 1 при errors.
"""
import argparse
import json
import re
import sys
from pathlib import Path

TASK_RE = re.compile(r"^- \[( |x|X)\] (\d+)\.(\d+)\s+(.*)$")
LOOSE_TASK_RE = re.compile(r"^\s*(?:[-*+]\s*)?(?:\[[^\]]*\]\s*)?(\d+)\.(\d+)(?:\s|$)")
GROUP_RE = re.compile(r"^##\s+(\d+)\.\s*(.*)$")
REF_RE = re.compile(r"\(design:\s*([^)]*)\)")
ID_RE = re.compile(r"\bD-(\d+)\b")
LINE_REF_RE = re.compile(r"design\.md:\d+")
BLOCK_RE = re.compile(r"^####\s+\[(MODIFIED|ADDED)\]\s+(D-\d+)\b")
RUN_RE = re.compile(r"→\s*ожидается|ожидается\s+PASS|\bPASS\b")


def strip_comments(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def design_blocks(design_text):
    return {m.group(2) for line in design_text.splitlines() if (m := BLOCK_RE.match(line))}


def check(tasks_text, design_text):
    errors, warnings = [], []
    blocks = design_blocks(strip_comments(design_text))
    if not blocks:
        errors.append("В design.md нет блоков `#### [MODIFIED|ADDED] D-N ...` — "
                      "сначала проставь идентификаторы блоков в design.")

    referenced = set()
    groups = []  # [{num, title, tasks: [(id, text, kind)]}]
    current = None

    for lineno, raw in enumerate(strip_comments(tasks_text).splitlines(), 1):
        line = raw.rstrip()
        if not line.strip():
            continue
        g = GROUP_RE.match(line)
        if g:
            current = {"num": g.group(1), "title": g.group(2).strip(), "tasks": [], "line": lineno}
            groups.append(current)
            continue
        m = TASK_RE.match(line)
        if not m:
            if LOOSE_TASK_RE.match(line):
                errors.append(f"tasks.md:{lineno}: задача не в формате `- [ ] N.M <действие>` "
                              f"(apply её не отследит): {line.strip()[:100]}")
            continue
        _, gnum, tnum, text = m.groups()
        tid = f"{gnum}.{tnum}"
        if current is None:
            errors.append(f"tasks.md:{lineno}: задача {tid} вне группы `## N. <название>`.")
        elif gnum != current["num"]:
            errors.append(f"tasks.md:{lineno}: задача {tid} лежит в группе {current['num']} — "
                          f"номер группы в номере задачи не совпадает.")

        if LINE_REF_RE.search(text):
            errors.append(f"tasks.md:{lineno}: задача {tid} ссылается на номер строки design.md — "
                          f"используй якорь `(design: D-N)`.")
        if "openspec/" in text:
            errors.append(f"tasks.md:{lineno}: задача {tid} затрагивает openspec/ — "
                          f"мастер-спеку обновляет архивация, это не задача apply.")

        if "git commit" in text:
            kind = "commit"
        elif RUN_RE.search(text) and "`" in text:
            kind = "run"
        else:
            kind = "impl"

        refs = []
        for rm in REF_RE.finditer(text):
            ids = ID_RE.findall(rm.group(1))
            if not ids:
                errors.append(f"tasks.md:{lineno}: задача {tid}: в `(design: ...)` нет идентификатора D-N.")
            refs.extend(f"D-{i}" for i in ids)
        if kind == "impl" and not refs:
            errors.append(f"tasks.md:{lineno}: задача {tid} без ссылки `(design: D-N)` — "
                          f"у задачи реализации или тестов должен быть источник в design.")
        for r in refs:
            if blocks and r not in blocks:
                errors.append(f"tasks.md:{lineno}: задача {tid} ссылается на {r}, "
                              f"такого блока в design.md нет.")
            referenced.add(r)
        if current is not None:
            current["tasks"].append((tid, text, kind))

    if not groups or not any(g["tasks"] for g in groups):
        errors.append("В tasks.md нет ни одной задачи в формате `- [ ] N.M ...`.")

    for g in groups:
        if not g["tasks"]:
            errors.append(f"Группа {g['num']} «{g['title']}» пуста.")
            continue
        kinds = [k for _, _, k in g["tasks"]]
        if kinds[-1] != "commit":
            errors.append(f"Группа {g['num']} «{g['title']}» не заканчивается коммитом "
                          f"(`git commit ...`).")
        if "run" not in kinds:
            warnings.append(f"Группа {g['num']} «{g['title']}»: нет задачи прогона тестов. "
                            f"Если в контексте проекта есть команда — добавь задачу перед коммитом.")
        if "impl" not in kinds:
            warnings.append(f"Группа {g['num']} «{g['title']}»: нет задач реализации.")

    for b in sorted(blocks - referenced, key=lambda x: int(x[2:])):
        errors.append(f"Блок {b} из design.md не закрыт ни одной задачей.")

    return errors, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="имя изменения")
    ap.add_argument("--changes-dir", required=True, help="каталог изменений (planningHome.changesDir)")
    args = ap.parse_args()

    root = Path(args.changes_dir) / args.name
    tasks, design = root / "tasks.md", root / "design.md"
    errors, warnings = [], []
    for f in (tasks, design):
        if not f.is_file():
            errors.append(f"Нет файла {f}.")
    if not errors:
        errors, warnings = check(tasks.read_text(encoding="utf-8"), design.read_text(encoding="utf-8"))

    print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings},
                     ensure_ascii=False, indent=2))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
