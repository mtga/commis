#!/usr/bin/env python3
"""Механическая проверка design.md изменения (артефакт design схемы de-workflow-with-qa).

Проверяет то, что не требует понимания смысла, — чтобы ревьюер занимался
только смыслом:
  - каждый блок «Планируемых изменений» `#### [MODIFIED|ADDED] D-N ...` имеет
    идентификатор, идентификаторы уникальны;
  - файл блока [MODIFIED] существует в репозитории (при --repo-root);
  - таблица «Привязка требований к коду» содержит колонку «Блок», каждая
    операция [ADDED]/[MODIFIED] дельты specs есть в таблице, каждый D-N из
    таблицы существует;
  - не осталось плейсхолдеров шаблона.

Использование:
  python3 check_design.py <name> --changes-dir <planningHome.changesDir> [--repo-root <корень репо>]

Вывод — JSON {"ok", "errors", "warnings"}; код возврата 1 при errors.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HEADING_RE = re.compile(r"^####\s+\[(MODIFIED|ADDED)\]\s*(.*)$")
ID_AT_START_RE = re.compile(r"^(D-\d+)\b")
ID_RE = re.compile(r"\bD-\d+\b")
FILE_RE = re.compile(r"^\s*-\s*\*\*Файл:\*\*\s*`([^`]+)`")
DELTA_OP_RE = re.compile(r"^###\s+\[(ADDED|MODIFIED|REMOVED|RENAMED)\]\s+`([^`]+)`")
TABLE_OP_RE = re.compile(r"\[(ADDED|MODIFIED|REMOVED|RENAMED)\]\s*`?([^`|]+?)`?\s*$")
PLACEHOLDERS = [
    "<ИмяКласса>", "<ИмяНовогоКласса>", "<Класс>", "<Аналог>", "<метод>", "<сигнатура>",
    "<путь от корня репозитория>", "<Файл>", "<расширение>", "<путь к образцу>",
    "<название изменения>", "<Решение 1>", "specs/.../",
]


def strip_comments(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def norm_spec_path(p):
    p = p.strip().strip("`").strip()
    for prefix in ("./", "openspec/specs/", "specs/"):
        if p.startswith(prefix):
            p = p[len(prefix):]
    return p


def section(text, title):
    """Текст раздела `## <title>` до следующего `## `."""
    m = re.search(rf"^##\s+{re.escape(title)}\s*$", text, flags=re.M)
    if not m:
        return None
    rest = text[m.end():]
    n = re.search(r"^##\s+", rest, flags=re.M)
    return rest[: n.start()] if n else rest


def delta_ops(specs_dir):
    ops = []
    for f in sorted(specs_dir.rglob("*.md")):
        for line in f.read_text(encoding="utf-8").splitlines():
            m = DELTA_OP_RE.match(line)
            if m:
                ops.append((m.group(1), norm_spec_path(m.group(2)), f.relative_to(specs_dir).as_posix()))
    return ops


def check(design_text, specs_dir, repo_root):
    errors, warnings = [], []
    raw = design_text
    text = strip_comments(design_text)
    lines = text.splitlines()

    # --- блоки D-N
    ids = []
    for i, line in enumerate(lines):
        m = HEADING_RE.match(line)
        if not m:
            continue
        op, rest = m.group(1), m.group(2).strip()
        idm = ID_AT_START_RE.match(rest)
        if not idm:
            errors.append(f"Блок без идентификатора: `{line.strip()}` — нужен формат "
                          f"`#### [{op}] D-N <класс или метод>`.")
            continue
        bid = idm.group(1)
        if bid in ids:
            errors.append(f"Идентификатор {bid} повторяется — у каждого блока свой D-N.")
        ids.append(bid)
        # файл блока
        path = None
        for nxt in lines[i + 1:]:
            if nxt.startswith("#"):
                break
            fm = FILE_RE.match(nxt)
            if fm:
                path = fm.group(1).replace("(новый)", "").strip()
                break
        if path is None:
            errors.append(f"{bid}: нет строки `- **Файл:** `<путь>``.")
        elif "..." in path or "<" in path:
            errors.append(f"{bid}: путь к файлу — плейсхолдер или сокращение: `{path}`. "
                          f"Нужен полный путь от корня репозитория.")
        elif repo_root is not None:
            exists = (repo_root / path).exists()
            if op == "MODIFIED" and not exists:
                errors.append(f"{bid}: файл [MODIFIED] не найден в репозитории: `{path}`.")
            if op == "ADDED" and exists:
                warnings.append(f"{bid}: файл [ADDED] уже существует: `{path}` — "
                                f"возможно, это [MODIFIED].")
    if not ids:
        errors.append("В design.md нет блоков `#### [MODIFIED|ADDED] D-N ...` в «Планируемых изменениях».")
    nums = sorted(int(x[2:]) for x in set(ids))
    if nums and nums != list(range(1, nums[-1] + 1)):
        warnings.append("Нумерация D-N с пропусками — допустимо, если блоки удалялись; "
                        "номера не переиспользуй.")

    # --- таблица привязки
    table = section(text, "Привязка требований к коду")
    table_ops, table_ids = set(), set()
    if table is None:
        errors.append("Нет раздела «## Привязка требований к коду».")
    else:
        rows = [r for r in table.splitlines() if r.strip().startswith("|")]
        header = rows[0] if rows else ""
        if rows and "Блок" not in header:
            errors.append("В таблице «Привязка требований к коду» нет колонки «Блок» с D-N.")
        for r in rows[1:]:
            cells = [c.strip() for c in r.strip().strip("|").split("|")]
            if not cells or set(cells[0]) <= set("-: "):
                continue
            om = TABLE_OP_RE.search(cells[0])
            if om:
                table_ops.add((om.group(1), norm_spec_path(om.group(2))))
            row_ids = set(ID_RE.findall(cells[-1])) if len(cells) >= 3 else set()
            if len(cells) >= 3 and not row_ids:
                errors.append(f"Строка таблицы привязки без D-N в колонке «Блок»: `{cells[0]}`.")
            table_ids |= row_ids
        for bid in sorted(table_ids - set(ids)):
            errors.append(f"Таблица привязки ссылается на {bid}, такого блока нет.")
        for bid in sorted(set(ids) - table_ids, key=lambda x: int(x[2:])):
            warnings.append(f"Блок {bid} не упомянут в таблице привязки — если это не тест или "
                            f"вспомогательная правка, проверь связь с дельтой.")

    # --- операции дельты в таблице
    if specs_dir.is_dir():
        table_paths = {p for _, p in table_ops}
        for op, path, src in delta_ops(specs_dir):
            covered = (op, path) in table_ops or path in table_paths or any(
                tp and (tp.endswith(path) or path.endswith(tp)) for tp in table_paths)
            if covered:
                continue
            msg = f"Операция дельты [{op}] `{path}` (из specs/{src}) отсутствует в таблице привязки."
            doc_only = path.endswith("index.md") or path.startswith("overview/")
            (errors if op in ("ADDED", "MODIFIED") and not doc_only else warnings).append(msg)
    else:
        warnings.append("Каталога specs/ нет (skip_specs?) — сверка таблицы с дельтой пропущена.")

    # --- плейсхолдеры
    found = sorted({p for p in PLACEHOLDERS if p in text})
    if found:
        errors.append("Остались плейсхолдеры шаблона: " + ", ".join(f"`{p}`" for p in found) + ".")
    if "<!--" in raw:
        warnings.append("Остались комментарии шаблона `<!-- -->` — удали их, они занимают контекст "
                        "следующих этапов.")
    return errors, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="имя изменения")
    ap.add_argument("--changes-dir", required=True, help="каталог изменений (planningHome.changesDir)")
    ap.add_argument("--repo-root", help="корень репозитория проекта — для проверки путей [MODIFIED]")
    args = ap.parse_args()

    root = Path(args.changes_dir) / args.name
    design = root / "design.md"
    if not design.is_file():
        errors, warnings = [f"Нет файла {design}."], []
    else:
        repo = Path(args.repo_root) if args.repo_root else None
        errors, warnings = check(design.read_text(encoding="utf-8"), root / "specs", repo)
        if repo is None:
            warnings.append("--repo-root не передан — существование файлов [MODIFIED] не проверено.")
    print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings},
                     ensure_ascii=False, indent=2))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
