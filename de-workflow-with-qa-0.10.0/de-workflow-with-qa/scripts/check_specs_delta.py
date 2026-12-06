#!/usr/bin/env python3
"""Механическая проверка дельты specs против плана (артефакт specs схемы de-workflow-with-qa).

Проверяет то, что раньше агент сверял «на глаз»:
  - план `outputs/specs-plan.md` есть, в нём указан режим;
  - режим иерархии: файлы дельты совпадают с планом один к одному, нет
    `specs/change.md`; режим одного файла: в `specs/change.md` есть секция на
    каждую строку плана и нет секций сверх плана;
  - в блоках [MODIFIED] md-файлов под адресом `####` следующая непустая
    строка — `**Было:**`, в блоке есть `**Стало:**`;
  - у каждого не-md файла дельты есть md-описание;
  - (предупреждения) строки из многострочного `Было`, которых нет в `Стало`;
  - (предупреждения, при --specs-root) новый сервис / интеграция / модуль
    без [MODIFIED] соответствующего index.md в плане.

Использование:
  python3 check_specs_delta.py <name> --changes-dir <planningHome.changesDir> \
      [--specs-root <planningHome.root>/openspec/specs]

Вывод — JSON {"ok", "errors", "warnings"}; код возврата 1 при errors.
"""
import argparse
import json
import re
import sys
from pathlib import Path

OPS = "ADDED|MODIFIED|REMOVED|RENAMED"
PLAN_LINE_RE = re.compile(rf"^\s*[-*]?\s*\[({OPS})\]\s+`?([^`\s]+)`?(?:\s*(?:→|->)\s*`?([^`\s]+)`?)?")
MODE_RE = re.compile(r"^\s*Режим:\s*(иерархия|один файл)", re.I)
SECTION_RE = re.compile(rf"^###\s+\[({OPS})\]\s+`([^`]+)`(?:\s*(?:→|->)\s*`([^`]+)`)?")
MAX_WARN_LINES = 40


def norm(p):
    p = p.strip().strip("`").strip()
    for prefix in ("./", "openspec/specs/", "specs/"):
        if p.startswith(prefix):
            p = p[len(prefix):]
    return p


def read_plan(plan_file):
    mode, entries = None, []
    for line in plan_file.read_text(encoding="utf-8").splitlines():
        mm = MODE_RE.match(line)
        if mm:
            mode = "single" if mm.group(1).lower() == "один файл" else "hierarchy"
            continue
        pm = PLAN_LINE_RE.match(line)
        if pm:
            entries.append((pm.group(1), norm(pm.group(2)), norm(pm.group(3)) if pm.group(3) else None))
    return mode, entries


def expected_alternatives(op, path, new):
    """Список групп «нужен хотя бы один файл из группы» для строки плана."""
    md = path.endswith(".md")
    if op in ("ADDED", "MODIFIED"):
        return [{path}] if md else [{path}, {path + ".md"}]
    if op == "REMOVED":
        return [{path}] if md else [{path + ".md"}]
    # RENAMED
    if md:
        return [{path, new}] if new else [{path}]
    return [{path + ".md", (new or path) + ".md"}]


def split_sections(text):
    """[(op, path, new, body_lines)] по заголовкам `### [OP] `path``."""
    sections, cur = [], None
    for line in text.splitlines():
        m = SECTION_RE.match(line)
        if m:
            cur = (m.group(1), norm(m.group(2)), norm(m.group(3)) if m.group(3) else None, [])
            sections.append(cur)
        elif line.startswith("### ") or line.startswith("## "):
            cur = None
        elif cur is not None:
            cur[3].append(line)
    return sections


def check_modified_blocks(where, body, errors, warnings, warn_budget):
    blocks, cur = [], None
    for line in body:
        if line.startswith("#### "):
            cur = [line, []]
            blocks.append(cur)
        elif cur is not None:
            if line.strip() == "---":
                cur = None
            else:
                cur[1].append(line)
    if not blocks:
        errors.append(f"{where}: секция [MODIFIED] без блоков `#### <заголовок раздела мастера>`.")
        return
    for head, lines in blocks:
        nonempty = [l for l in lines if l.strip()]
        addr = head[5:].strip()
        if not nonempty or not nonempty[0].lstrip().startswith("**Было:**"):
            errors.append(f"{where}: под адресом `#### {addr}` следующая непустая строка должна быть "
                          f"`**Было:**` — иначе sync не опознает блок.")
            continue
        joined = "\n".join(lines)
        if "**Стало:**" not in joined:
            errors.append(f"{where}: в блоке `#### {addr}` нет поля `**Стало:**`.")
            continue
        was_part, became_part = joined.split("**Стало:**", 1)
        was_part = was_part.split("**Было:**", 1)[1]
        was = [l.strip() for l in was_part.splitlines() if l.strip() and l.strip() != "—"]
        became = {l.strip() for l in became_part.splitlines() if l.strip()}
        if len(was) >= 2:  # многострочное «Было» — дословный текст мастера
            for l in was:
                if l not in became and warn_budget[0] > 0:
                    warn_budget[0] -= 1
                    warnings.append(f"{where} / `#### {addr}`: строка есть в Было, нет в Стало — "
                                    f"намеренное удаление или пропуск при перепечатке? «{l[:120]}»")


def index_warnings(entries, specs_root):
    """Новый сервис / интеграция / модуль / раздел без [MODIFIED] индекса в плане."""
    out = []
    planned = {(op, p) for op, p, _ in entries}
    planned_paths = {p for _, p, _ in entries}
    for op, path, _ in entries:
        if op != "ADDED":
            continue
        parts = path.split("/")
        unit, index = None, None
        if parts[0] == "services" and len(parts) >= 3:
            unit, index = "services/" + parts[1], "services/index.md"
        elif parts[0] == "integrations" and len(parts) >= 4:
            unit, index = "/".join(parts[:3]), "integrations/index.md"
        elif parts[0] == "common" and len(parts) >= 3:
            unit, index = "common/" + parts[1], "common/index.md"
        elif len(parts) >= 2 and not (specs_root / parts[0]).exists():
            unit, index = parts[0], "index.md"
        if not unit or (specs_root / unit).exists():
            continue
        if ("MODIFIED", index) in planned or index in planned_paths:
            continue
        out.append(f"[ADDED] `{path}` вводит новый раздел `{unit}/`, а в плане нет [MODIFIED] `{index}` "
                   f"(строка индекса — по spec-guide.md «Индексы и глоссарий»).")
    return sorted(set(out))


def check(change_root, specs_root):
    errors, warnings = [], []
    plan_file = change_root / "outputs" / "specs-plan.md"
    specs_dir = change_root / "specs"
    if not plan_file.is_file():
        return [f"Нет плана {plan_file} — запиши его в ШАГЕ 2 артефакта specs."], []
    mode, entries = read_plan(plan_file)
    if mode is None:
        errors.append("В плане нет строки `Режим: иерархия` или `Режим: один файл`.")
    if not entries:
        errors.append("В плане нет ни одной строки `- [OP] `<путь>``.")
    if not specs_dir.is_dir():
        return errors + [f"Нет каталога {specs_dir}."], warnings

    actual = {f.relative_to(specs_dir).as_posix() for f in specs_dir.rglob("*") if f.is_file()}
    warn_budget = [MAX_WARN_LINES]

    if mode == "hierarchy":
        if "change.md" in actual:
            errors.append("Режим иерархии, но есть `specs/change.md` — в этом режиме общего файла нет.")
        allowed = set()
        for op, path, new in entries:
            for group in expected_alternatives(op, path, new):
                allowed |= group
                if not (group & actual):
                    errors.append(f"Строка плана [{op}] `{path}`: нет файла дельты "
                                  f"{' или '.join('specs/' + g for g in sorted(group))}.")
        for extra in sorted(actual - allowed - {"change.md"}):
            errors.append(f"Файл дельты `specs/{extra}` не из плана — добавь строку в план "
                          f"(согласовав с пользователем) или убери файл.")
        md_files = [p for p in sorted(actual) if p.endswith(".md") and p != "change.md"]
    elif mode == "single":
        if "change.md" not in actual:
            errors.append("Режим одного файла, но нет `specs/change.md`.")
        md_files = ["change.md"] if "change.md" in actual else []
    else:
        md_files = [p for p in sorted(actual) if p.endswith(".md")]

    # структура секций
    single_sections = []
    for rel in md_files:
        text = (specs_dir / rel).read_text(encoding="utf-8")
        sections = split_sections(text)
        if not sections:
            errors.append(f"specs/{rel}: нет секций `### [ADDED|MODIFIED|REMOVED|RENAMED] `<путь>``.")
            continue
        if mode == "single":
            single_sections = sections
        for op, path, _, body in sections:
            if op == "MODIFIED" and path.endswith(".md"):
                check_modified_blocks(f"specs/{rel}", body, errors, warnings, warn_budget)
            if mode == "hierarchy":
                own = rel[:-3] if not path.endswith(".md") and rel.endswith(".md") else rel
                if path != rel and path != own:
                    warnings.append(f"specs/{rel}: секция [{op}] про `{path}` — в режиме иерархии файл "
                                    f"описывает только свой файл мастера.")

    if mode == "single" and "change.md" in actual:
        sec = {(op, path) for op, path, _, _ in single_sections}
        for op, path, _ in entries:
            if (op, path) not in sec:
                errors.append(f"Строка плана [{op}] `{path}`: в `specs/change.md` нет секции "
                              f"`### [{op}] `{path}``.")
        plan_set = {(op, path) for op, path, _ in entries}
        for op, path in sorted(sec - plan_set):
            errors.append(f"`specs/change.md`: секция [{op}] `{path}` не из плана.")

    # не-md файлы без описания
    change_text = (specs_dir / "change.md").read_text(encoding="utf-8") if "change.md" in actual else ""
    for rel in sorted(p for p in actual if not p.endswith(".md")):
        if rel + ".md" in actual or (mode == "single" and rel in change_text):
            continue
        errors.append(f"Не-md файл `specs/{rel}` без md-описания (`{rel}.md`) — он невидим для синхронизации.")

    if specs_root is not None and specs_root.is_dir():
        warnings.extend(index_warnings(entries, specs_root))
    if warn_budget[0] == 0:
        warnings.append(f"Предупреждений «Было/Стало» больше {MAX_WARN_LINES} — показаны первые.")
    return errors, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="имя изменения")
    ap.add_argument("--changes-dir", required=True, help="каталог изменений (planningHome.changesDir)")
    ap.add_argument("--specs-root", help="корень мастер-спеки — для проверки строк индексов")
    args = ap.parse_args()
    root = Path(args.changes_dir) / args.name
    errors, warnings = check(root, Path(args.specs_root) if args.specs_root else None)
    print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings},
                     ensure_ascii=False, indent=2))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
