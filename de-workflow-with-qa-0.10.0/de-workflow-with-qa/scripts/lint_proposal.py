#!/usr/bin/env python3
"""Линтер proposal.md (артефакт proposal схемы de-workflow-with-qa).

errors — то, что ломает документ: нет обязательного раздела, раздел пуст
(нужно «Нет: <почему>»), остались комментарии шаблона.

warnings — эвристические кандидаты в детали реализации (CamelCase,
snake_case, пути API, HTTP-методы, код в обратных кавычках, технические
термины). Это подсказки ревьюеру, а не вердикт: бизнес-термин может
совпасть с шаблоном.

Использование:
  python3 lint_proposal.py <name> --changes-dir <planningHome.changesDir>

Вывод — JSON {"ok", "errors", "warnings"}; код возврата 1 при errors.
"""
import argparse
import json
import re
import sys
from pathlib import Path

REQUIRED = [
    ("##", "Почему"), ("##", "Что меняется"), ("##", "Границы"), ("###", "В scope"),
    ("###", "Вне scope"), ("##", "Сценарии"), ("##", "Критерии приёмки"), ("##", "Влияние"),
]
HEURISTICS = [
    (re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+\b"), "CamelCase — имя класса?"),
    (re.compile(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b"), "snake_case — поле или таблица БД?"),
    (re.compile(r"(?<![\w.])/(?:api|v\d+)(?:/[\w{}.-]+)*"), "путь API"),
    (re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\b"), "HTTP-метод"),
    (re.compile(r"`[^`]+`"), "код в обратных кавычках"),
    (re.compile(r"\b(?:DTO|REST|JSON|SQL|Kafka|endpoint)\b|эндпоинт|таблиц[аеуыи]|колонк|"
                r"\bкласс[аеуы]?\b|\bметод[аеуы]?\b|паттерн|репозитори[йяю]", re.I),
     "технический термин"),
]
MAX_WARNINGS = 30


def lint(text):
    errors, warnings = [], []
    if "<!--" in text:
        errors.append("Остались комментарии шаблона `<!-- -->` — удали их.")
    clean = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    lines = clean.splitlines()

    heads = {}
    for i, line in enumerate(lines):
        m = re.match(r"^(#{2,3})\s+(.*?)\s*$", line)
        if m:
            heads.setdefault((m.group(1), m.group(2)), i)
    for level, title in REQUIRED:
        if (level, title) not in heads:
            errors.append(f"Нет обязательного раздела `{level} {title}`.")
            continue
        start = heads[(level, title)] + 1
        body = []
        for line in lines[start:]:
            if re.match(r"^#{2,3}\s+", line):
                break
            if line.strip():
                body.append(line)
        if not body and title != "Границы":
            errors.append(f"Раздел `{title}` пуст — если пунктов нет, напиши одной строкой «Нет: <почему>».")

    seen = set()
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith("#"):
            continue
        for rx, label in HEURISTICS:
            for m in rx.finditer(line):
                key = (label, m.group(0))
                if key in seen:
                    continue
                seen.add(key)
                if len(warnings) < MAX_WARNINGS:
                    warnings.append(f"proposal.md:{i}: {label}: «{m.group(0)}»")
    if len(seen) > MAX_WARNINGS:
        warnings.append(f"… и ещё {len(seen) - MAX_WARNINGS} кандидатов.")
    return errors, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="имя изменения")
    ap.add_argument("--changes-dir", required=True, help="каталог изменений (planningHome.changesDir)")
    args = ap.parse_args()
    f = Path(args.changes_dir) / args.name / "proposal.md"
    if not f.is_file():
        errors, warnings = [f"Нет файла {f}."], []
    else:
        errors, warnings = lint(f.read_text(encoding="utf-8"))
    print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings},
                     ensure_ascii=False, indent=2))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
