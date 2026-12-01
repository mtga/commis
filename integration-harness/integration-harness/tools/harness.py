#!/usr/bin/env python3
"""Детерминированный оркестратор: какие фазы готовы, что делать дальше, проверка артефактов.

  python tools/harness.py init <slug>          # новая задача work/<slug>/, становится текущей
  python tools/harness.py use <slug>           # переключить текущую задачу
  python tools/harness.py status               # фазы + СЛЕДУЮЩИЙ ШАГ (запускайте после каждого шага)
  python tools/harness.py check [фаза]         # подробные ошибки фазы (по умолчанию — текущей)
  python tools/harness.py new card <opId>      # карточка операции из шаблона (+ spec/ops/<opId>.md)
  python tools/harness.py new doc <page_id>    # заметка по странице Confluence
  python tools/harness.py new proposal|review
  python tools/harness.py bundle               # пакет для кодогенерации: handoff/

Модель не решает, что делать дальше, — это решает `status`.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

import hlib

PLACEHOLDER = "<заполнить"
PROBER_MARK = "(заполняет prober)"
REF_RX = re.compile(r"\[(code|doc|call|spec):([^\]\s]+)\]")
Q_RX = re.compile(r"^\s*[-*]\s*(Q\d+)\s*[:.)—-]", re.M)
SEL_RX = re.compile(r"^\|\s*(Q\d+)\s*\|\s*`?([A-Za-z0-9_.\-]+|—|-)`?\s*\|", re.M)
DOC_RX = re.compile(r"^\s*-\s*([A-Za-z0-9_.\-]+)\s*\|", re.M)
MAX_REVIEW_ROUNDS = 2

SECTIONS = {
    "questions": ["## Цель", "## Вопросы к сервису", "## Ограничения", "## Ключевые слова"],
    "search": ["## Запросы", "## К прочтению", "## Отброшено"],
    "doc": ["## Источник", "## Суть", "## Факты", "## Относится к вопросам"],
    "card": ["## Зачем", "## Контракт", "## Поведение", "## Ошибки", "## Гипотезы для проверки",
             "## Результаты проб", "## Неизвестно"],
    "proposal": ["## Резюме", "## Сценарий", "## Используемые операции", "## Маппинг данных",
                 "## Авторизация", "## Ошибки, ретраи, таймауты", "## Идемпотентность и согласованность",
                 "## Расхождения", "## Риски", "## Открытые вопросы"],
    "review": ["## Вердикт", "## Замечания"],
}


@dataclass
class Result:
    ok: bool
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)  # конкретные элементы, которые осталось сделать


# ---------- разбор markdown ----------

COMMENT_RX = re.compile(r"<!--.*?-->", re.S)


def strip_comments(text: str) -> str:
    return COMMENT_RX.sub("", text)


def sections(text: str) -> dict[str, str]:
    text = strip_comments(text)
    out, cur, buf = {}, None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if cur is not None:
                out[cur] = "\n".join(buf)
            cur, buf = line.strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf)
    return out


def get_section(secs: dict[str, str], prefix: str) -> str | None:
    for k, v in secs.items():
        if k.startswith(prefix):
            return v
    return None


def check_sections(path: Path, kind: str, res: Result, skip_placeholder_in: tuple[str, ...] = ()) -> str:
    rel = f"{path.parent.name}/{path.name}" if path.parent.name in ("docs", "cards") else path.name
    if not path.exists():
        res.problems.append(f"нет файла {rel}")
        return ""
    text = path.read_text(encoding="utf-8")
    secs = sections(text)
    for s in SECTIONS[kind]:
        body = get_section(secs, s)
        if body is None:
            res.problems.append(f"{rel}: нет раздела '{s}'")
        elif not body.strip():
            res.problems.append(f"{rel}: раздел '{s}' пуст (если нечего писать — напишите 'нет')")
        elif PLACEHOLDER in body and not any(s.startswith(x) for x in skip_placeholder_in):
            res.problems.append(f"{rel}: в разделе '{s}' остался шаблон '{PLACEHOLDER}…>'")
    return text


def check_refs(cfg, tdir: Path, text: str, where: str, res: Result, spec_ids: set[str]) -> int:
    refs = REF_RX.findall(strip_comments(text))
    repo = cfg["code"].get("repo_dir")
    for kind, val in refs:
        if kind == "call":
            if not re.fullmatch(r"\d+", val) or not list((tdir / "calls").glob(f"{int(val):03d}-*.json")):
                res.problems.append(f"{where}: ссылка [call:{val}] — нет такого вызова в calls/")
        elif kind == "spec":
            if val not in spec_ids:
                res.problems.append(f"{where}: ссылка [spec:{val}] — нет такой операции в спеке")
        elif kind == "doc":
            if not (tdir / "docs" / f"{val}.md").exists() and not val.startswith("http"):
                res.problems.append(f"{where}: ссылка [doc:{val}] — нет заметки docs/{val}.md")
        elif kind == "code" and repo:
            m = re.match(r"(.+?):(\d+)(?:-\d+)?$", val)
            fp = (cfg["_root"] / repo / (m.group(1) if m else val))
            if not fp.exists():
                res.warnings.append(f"{where}: [code:{val}] — файл не найден в {repo} (ок, если читали через MCP)")
            elif m and int(m.group(2)) > sum(1 for _ in fp.open(encoding="utf-8", errors="ignore")):
                res.problems.append(f"{where}: [code:{val}] — в файле меньше строк")
    return len(refs)


# ---------- контекст задачи ----------

class Ctx:
    def __init__(self, cfg, tdir: Path):
        self.cfg, self.t = cfg, tdir
        self._spec = None

    @property
    def spec(self):
        if self._spec is None and hlib.spec_path(self.t).exists():
            self._spec = hlib.load_spec(self.t)
        return self._spec

    @property
    def spec_ids(self) -> set[str]:
        return {o[0] for o in hlib.iter_ops(self.spec)} if self.spec else set()

    def questions(self) -> list[str]:
        p = self.t / "01-questions.md"
        if not p.exists():
            return []
        sec = get_section(sections(p.read_text(encoding="utf-8")), "## Вопросы к сервису") or ""
        return list(dict.fromkeys(Q_RX.findall(sec)))

    def selected(self) -> list[tuple[str, str]]:
        p = self.t / "04-selected.md"
        if not p.exists():
            return []
        return SEL_RX.findall(p.read_text(encoding="utf-8"))

    def selected_ops(self) -> list[str]:
        return list(dict.fromkeys(op for _, op in self.selected() if op not in ("—", "-")))

    def calls_by_op(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for p in sorted((self.t / "calls").glob("*.json")):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if rec.get("op"):
                out.setdefault(rec["op"], []).append(rec["id"])
        return out

    def doc_pages(self) -> list[str]:
        p = self.t / "docs" / "_search.md"
        if not p.exists():
            return []
        sec = get_section(sections(p.read_text(encoding="utf-8")), "## К прочтению") or ""
        return [x for x in DOC_RX.findall(sec) if not x.startswith("<")]


# ---------- проверки фаз ----------

def ph_brief(c: Ctx) -> Result:
    r = Result(True)
    p = c.t / "00-brief.md"
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    if len(text.strip()) < 40 or PLACEHOLDER in text:
        r.problems.append("00-brief.md не заполнен: вставьте бизнес-постановку (это делает человек)")
    r.ok = not r.problems
    return r


def ph_questions(c: Ctx) -> Result:
    r = Result(True)
    check_sections(c.t / "01-questions.md", "questions", r)
    if not c.questions():
        r.problems.append("01-questions.md: в разделе 'Вопросы к сервису' нет строк вида '- Q1: …'")
    r.ok = not r.problems
    return r


def ph_spec(c: Ctx) -> Result:
    r = Result(True)
    if not hlib.spec_path(c.t).exists():
        r.problems.append("спека не скачана")
        r.todo.append("python tools/api_call.py spec")
    elif not (c.t / "spec" / "index.md").exists():
        r.problems.append("нет индекса spec/index.md")
        r.todo.append("python tools/spec_index.py")
    r.ok = not r.problems
    return r


def ph_docs(c: Ctx) -> Result:
    r = Result(True)
    text = check_sections(c.t / "docs" / "_search.md", "search", r)
    if not text:
        r.ok = False
        return r
    for pid in c.doc_pages():
        note = c.t / "docs" / f"{pid}.md"
        if not note.exists() or PLACEHOLDER in note.read_text(encoding="utf-8"):
            r.todo.append(pid)
            continue
        nr = Result(True)
        ntext = check_sections(note, "doc", nr)
        check_refs(c.cfg, c.t, ntext, f"docs/{pid}.md", nr, c.spec_ids)
        r.problems += nr.problems
        r.warnings += nr.warnings
    if r.todo:
        r.problems.append(f"не прочитаны (нет заметки или в ней шаблон): {', '.join(r.todo)}")
    if not c.doc_pages():
        r.warnings.append("в 'К прочтению' нет страниц — убедитесь, что поиск действительно пуст")
    r.ok = not r.problems
    return r


def ph_select(c: Ctx) -> Result:
    r = Result(True)
    p = c.t / "04-selected.md"
    if not p.exists():
        r.problems.append("нет 04-selected.md")
        r.ok = False
        return r
    text = p.read_text(encoding="utf-8")
    if PLACEHOLDER in text:
        r.problems.append("04-selected.md: остался шаблон")
    rows = c.selected()
    if not rows:
        r.problems.append("04-selected.md: нет строк таблицы вида '| Q1 | `opId` | зачем |'")
    ids = c.spec_ids
    for q, op in rows:
        if op not in ("—", "-") and op not in ids:
            r.problems.append(f"04-selected.md: {q} → '{op}' — нет такой операции в спеке")
    covered = {q for q, _ in rows}
    for q in c.questions():
        if q not in covered:
            r.problems.append(f"04-selected.md: вопрос {q} не покрыт (если API не отвечает — строка с '—' и причиной)")
    r.ok = not r.problems
    return r


def ph_cards(c: Ctx) -> Result:
    r = Result(True)
    for op in c.selected_ops():
        p = c.t / "cards" / f"{op}.md"
        if not p.exists() or PLACEHOLDER in p.read_text(encoding="utf-8").split("## Результаты проб")[0]:
            r.todo.append(op)
            continue
        cr = Result(True)
        text = check_sections(p, "card", cr, skip_placeholder_in=("## Результаты проб",))
        n = check_refs(c.cfg, c.t, text, f"cards/{op}.md", cr, c.spec_ids)
        if n == 0:
            cr.problems.append(f"cards/{op}.md: нет ни одной ссылки-доказательства [code:…]/[doc:…]/[spec:…]")
        hyp = get_section(sections(text), "## Гипотезы для проверки") or ""
        if not re.search(r"\bH\d+\b", hyp) and "нет" not in hyp.lower():
            cr.problems.append(f"cards/{op}.md: в 'Гипотезы для проверки' нет пунктов H1, H2… (или 'нет')")
        r.problems += cr.problems
        r.warnings += cr.warnings
    if r.todo:
        r.problems.append(f"нет карточек или не заполнены: {', '.join(r.todo)}")
    r.ok = not r.problems
    return r


def ph_probes(c: Ctx) -> Result:
    r = Result(True)
    calls = c.calls_by_op()
    for op in c.selected_ops():
        p = c.t / "cards" / f"{op}.md"
        text = p.read_text(encoding="utf-8") if p.exists() else ""
        sec = get_section(sections(text), "## Результаты проб") or ""
        skipped = "Проба: пропущена" in sec
        if PROBER_MARK in sec or PLACEHOLDER in sec or (op not in calls and not skipped):
            r.todo.append(op)
            continue
        if op in calls and not REF_RX.search(sec) and not skipped:
            r.problems.append(f"cards/{op}.md: в 'Результаты проб' нет ссылок [call:NNN]")
    if r.todo:
        r.problems.append(f"не проверены пробами: {', '.join(r.todo)}")
    d = c.t / "06-discrepancies.md"
    if not d.exists() or PLACEHOLDER in d.read_text(encoding="utf-8"):
        r.problems.append("06-discrepancies.md не заполнен (если расхождений нет — так и написать)")
    r.ok = not r.problems
    return r


def ph_proposal(c: Ctx) -> Result:
    r = Result(True)
    p = c.t / "07-proposal.md"
    text = check_sections(p, "proposal", r)
    if text:
        n = check_refs(c.cfg, c.t, text, "07-proposal.md", r, c.spec_ids)
        if n < 5:
            r.problems.append(f"07-proposal.md: всего {n} ссылок-доказательств — утверждения не подкреплены")
        used = get_section(sections(text), "## Используемые операции") or ""
        sel = set(c.selected_ops())
        for kind, val in REF_RX.findall(strip_comments(used)):
            if kind == "spec" and val not in sel:
                r.warnings.append(f"07-proposal.md: операция {val} не входит в 04-selected.md — добавьте её туда")
        if "```mermaid" not in (get_section(sections(text), "## Сценарий") or ""):
            r.warnings.append("07-proposal.md: в 'Сценарий' нет mermaid sequenceDiagram")
    r.ok = not r.problems
    return r


def review_state(c: Ctx) -> tuple[str | None, int]:
    p = c.t / "08-review.md"
    if not p.exists():
        return None, 0
    text = strip_comments(p.read_text(encoding="utf-8"))
    m = re.search(r"Вердикт:\s*(ГОТОВО|ДОРАБОТАТЬ)", text)
    rnd = re.search(r"Раунд:\s*(\d+)", text)
    return (m.group(1) if m else None), (int(rnd.group(1)) if rnd else 1)


def ph_review(c: Ctx) -> Result:
    r = Result(True)
    p, prop = c.t / "08-review.md", c.t / "07-proposal.md"
    check_sections(p, "review", r)
    verdict, rnd = review_state(c)
    if p.exists() and verdict is None:
        r.problems.append("08-review.md: нет строки 'Вердикт: ГОТОВО' или 'Вердикт: ДОРАБОТАТЬ'")
    if p.exists() and prop.exists() and prop.stat().st_mtime > p.stat().st_mtime:
        r.problems.append("proposal изменён после ревью — нужно повторное ревью")
        r.todo.append("re-review")
    elif verdict == "ДОРАБОТАТЬ":
        r.problems.append(f"ревью (раунд {rnd}) требует доработки")
        r.todo.append("fix" if rnd < MAX_REVIEW_ROUNDS else "human")
    r.ok = not r.problems
    return r


def ph_bundle(c: Ctx) -> Result:
    r = Result(True)
    h = c.t / "handoff"
    for f in ("07-proposal.md", "openapi-subset.json"):
        if not (h / f).exists():
            r.problems.append(f"нет handoff/{f}")
    prop = c.t / "07-proposal.md"
    if not r.problems and prop.exists() and prop.stat().st_mtime > (h / "07-proposal.md").stat().st_mtime:
        r.problems.append("proposal изменён после сборки пакета — пересоберите")
    if r.problems:
        r.todo.append("python tools/harness.py bundle")
    r.ok = not r.problems
    return r


PHASES = [
    ("brief", "Бизнес-постановка", ph_brief),
    ("questions", "Вопросы к сервису", ph_questions),
    ("spec", "Спека и индекс", ph_spec),
    ("docs", "Confluence", ph_docs),
    ("select", "Выбор операций", ph_select),
    ("cards", "Карточки операций", ph_cards),
    ("probes", "Пробы на стенде", ph_probes),
    ("proposal", "Proposal", ph_proposal),
    ("review", "Ревью", ph_review),
    ("bundle", "Пакет для кодогенерации", ph_bundle),
]


def next_step(c: Ctx, key: str, res: Result) -> str:
    t = res.todo
    if key == "brief":
        return "СТОП. Человек должен заполнить 00-brief.md бизнес-постановкой."
    if key == "questions":
        return ("Прочитай 00-brief.md и заполни 01-questions.md по шаблону: цель, вопросы Q1..Qn "
                "(что нужно получить/сделать в чужом сервисе), ограничения, ключевые слова для поиска.")
    if key == "spec":
        return "Выполни: " + t[0]
    if key == "docs":
        if not (c.t / "docs" / "_search.md").exists() or any("_search.md" in p for p in res.problems):
            return ("Поищи в Confluence (MCP, CQL по ключевым словам из 01-questions.md, 2–4 запроса). "
                    "Заполни docs/_search.md: в 'К прочтению' не более 8 страниц строками "
                    "'- <page_id> | <название> | <url>', остальные — в 'Отброшено'. Страницы сам НЕ читай.")
        if t:
            return ("Для КАЖДОЙ страницы: python tools/harness.py new doc <page_id>, затем сабагент doc-reader "
                    "с этим page_id (по одному на страницу, можно параллельно): " + ", ".join(t))
        return "Исправь ошибки в заметках (см. выше) — или перезапусти doc-reader для этой страницы."
    if key == "select":
        return ("Запусти сабагента op-selector: он сопоставит Q из 01-questions.md с индексом spec/index.md "
                "и заметками docs/ и заполнит 04-selected.md.")
    if key == "cards":
        if t:
            return ("Для КАЖДОЙ операции: python tools/harness.py new card <opId>, затем сабагент "
                    "endpoint-analyst с этим opId (по одному на операцию): " + ", ".join(t))
        return "Исправь ошибки в карточках (см. выше) — перезапусти endpoint-analyst для проблемной операции."
    if key == "probes":
        if t:
            return "Для КАЖДОЙ операции запусти сабагента prober (по одному): " + ", ".join(t)
        return ("Заполни 06-discrepancies.md: собери из карточек раздел 'Результаты проб' все расхождения "
                "спека/код/дока/стенд (или напиши 'Расхождений не обнаружено').")
    if key == "proposal":
        return ("Если 07-proposal.md нет: python tools/harness.py new proposal. "
                "Затем сабагент synthesizer (читает только 01-questions, 04-selected, cards/, 06-discrepancies).")
    if key == "review":
        if not (c.t / "08-review.md").exists() or "re-review" in t:
            return "python tools/harness.py new review (если файла нет), затем сабагент critic."
        if "human" in t:
            return ("СТОП. Ревью не прошло за " + str(MAX_REVIEW_ROUNDS) +
                    " раунда. Покажи человеку замечания из 08-review.md и спроси, как поступить.")
        return "Сабагент synthesizer в режиме доработки: исправить 07-proposal.md по замечаниям из 08-review.md."
    if key == "bundle":
        return "Выполни: python tools/harness.py bundle"
    return "?"


def evaluate(c: Ctx):
    rows, current = [], None
    for key, title, fn in PHASES:
        if current is not None:
            rows.append((key, title, None))
            continue
        res = fn(c)
        rows.append((key, title, res))
        if not res.ok:
            current = (key, res)
    return rows, current


# ---------- команды ----------

def cmd_init(cfg, args):
    base = hlib.work_base(cfg)
    d = base / args.slug
    if d.exists():
        hlib.die(f"задача {args.slug} уже есть; переключиться: harness.py use {args.slug}")
    tpl = cfg["_root"] / "templates"
    for sub in ("spec", "docs", "cards", "calls"):
        (d / sub).mkdir(parents=True)
    for name, dst in (("brief.md", "00-brief.md"), ("questions.md", "01-questions.md"),
                      ("search.md", "docs/_search.md"), ("selected.md", "04-selected.md"),
                      ("discrepancies.md", "06-discrepancies.md")):
        shutil.copy(tpl / name, d / dst)
    (base / ".current").write_text(args.slug, encoding="utf-8")
    print(f"создана задача {d.relative_to(cfg['_root'])}. Вставьте бизнес-постановку в 00-brief.md.")


def cmd_use(cfg, args):
    base = hlib.work_base(cfg)
    if not (base / args.slug).exists():
        hlib.die(f"нет задачи {args.slug}")
    (base / ".current").write_text(args.slug, encoding="utf-8")
    print(f"текущая задача: {args.slug}")


def print_result(res: Result, limit: int = 25):
    for p in res.problems[:limit]:
        print(f"  ✖ {p}")
    if len(res.problems) > limit:
        print(f"  … ещё {len(res.problems) - limit}; подробно: harness.py check")
    for w in res.warnings[:10]:
        print(f"  ! {w}")


def cmd_status(cfg, args):
    c = Ctx(cfg, hlib.task_dir(cfg, args.task))
    rows, current = evaluate(c)
    print(f"Задача: {c.t.name}")
    if c.spec:
        info = c.spec.get("info") or {}
        print(f"API на стенде: {info.get('title', '?')} v{info.get('version', '?')}")
    for key, title, res in rows:
        mark = "·" if res is None else ("✔" if res.ok else "▶")
        print(f" {mark} {key:<10} {title}")
    if current is None:
        print("\nВСЁ ГОТОВО. Пакет для кодогенерации: " + str((c.t / "handoff").relative_to(cfg["_root"])))
        return
    key, res = current
    print(f"\nТЕКУЩАЯ ФАЗА: {key}")
    print_result(res, 8)
    print(f"\nСЛЕДУЮЩИЙ ШАГ: {next_step(c, key, res)}")
    print("После шага снова: python tools/harness.py status")


def cmd_check(cfg, args):
    c = Ctx(cfg, hlib.task_dir(cfg, args.task))
    if args.phase:
        fn = {k: f for k, _, f in PHASES}.get(args.phase)
        if not fn:
            hlib.die("фазы: " + ", ".join(k for k, _, _ in PHASES))
        res, key = fn(c), args.phase
    else:
        _, cur = evaluate(c)
        if cur is None:
            print("все фазы пройдены")
            return
        key, res = cur
    print(f"фаза {key}: {'OK' if res.ok else 'есть проблемы'}")
    print_result(res, 200)
    sys.exit(0 if res.ok else 1)


def cmd_new(cfg, args):
    c = Ctx(cfg, hlib.task_dir(cfg, args.task))
    tpl = cfg["_root"] / "templates"
    kind = args.kind
    if kind in ("card", "doc") and not args.name:
        hlib.die(f"укажите имя: harness.py new {kind} <{'opId' if kind == 'card' else 'page_id'}>")
    if kind == "card":
        if args.name not in c.spec_ids:
            hlib.die(f"операции '{args.name}' нет в спеке")
        dst = c.t / "cards" / f"{args.name}.md"
        import spec_op
        (c.t / "spec" / "ops").mkdir(parents=True, exist_ok=True)
        full = spec_op.op_card(c.spec, args.name, 3, True)
        (c.t / "spec" / "ops" / f"{args.name}.md").write_text(full, encoding="utf-8")
        _, m, p, _, _ = hlib.find_op(c.spec, args.name)
        text = (tpl / "card.md").read_text(encoding="utf-8").replace("{{opId}}", args.name) \
            .replace("{{method}}", m).replace("{{path}}", p)
    elif kind == "doc":
        dst = c.t / "docs" / f"{args.name}.md"
        text = (tpl / "doc.md").read_text(encoding="utf-8").replace("{{page_id}}", args.name)
    elif kind == "proposal":
        dst = c.t / "07-proposal.md"
        text = (tpl / "proposal.md").read_text(encoding="utf-8")
    elif kind == "review":
        dst = c.t / "08-review.md"
        _, rnd = review_state(c)
        text = (tpl / "review.md").read_text(encoding="utf-8").replace(
            "{{round}}", str(rnd + 1 if dst.exists() else 1))
    else:
        hlib.die("типы: card, doc, proposal, review")
    if dst.exists() and kind != "review":
        print(f"уже есть: {dst.relative_to(cfg['_root'])} (не перезаписан)")
        return
    dst.write_text(text, encoding="utf-8")
    print(f"создан: {dst.relative_to(cfg['_root'])}")
    if kind == "card":
        print(f"полный контракт: {(c.t / 'spec' / 'ops' / (args.name + '.md')).relative_to(cfg['_root'])}")


def cmd_bundle(cfg, args):
    c = Ctx(cfg, hlib.task_dir(cfg, args.task))
    verdict, _ = review_state(c)
    if verdict != "ГОТОВО" and not args.force:
        hlib.die("ревью не в статусе ГОТОВО (флаг --force — собрать всё равно)")
    import spec_filter
    h = c.t / "handoff"
    if h.exists():
        shutil.rmtree(h)
    (h / "wiremock" / "mappings").mkdir(parents=True)
    shutil.copy(c.t / "07-proposal.md", h / "07-proposal.md")
    ops = c.selected_ops()
    sub, missing = spec_filter.filter_spec(c.spec, ops)
    (h / "openapi-subset.json").write_text(json.dumps(sub, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copytree(c.t / "cards", h / "cards")

    base_path = urllib.parse.urlparse(cfg["stand"].get("base_url", "")).path.rstrip("/")
    mappings = []
    for p in sorted((c.t / "calls").glob("*.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("op") not in ops or not rec.get("status") or rec["status"] >= 500:
            continue
        u = urllib.parse.urlparse(rec["url"])
        path = u.path[len(base_path):] if base_path and u.path.startswith(base_path) else u.path
        req = {"method": rec["method"], "urlPath": path}
        qs = urllib.parse.parse_qsl(u.query)
        if qs:
            req["queryParameters"] = {k: {"equalTo": v} for k, v in qs}
        if rec.get("request_body") is not None:
            req["bodyPatterns"] = [{"equalToJson": rec["request_body"], "ignoreExtraElements": True}]
        resp = {"status": rec["status"], "headers": {"Content-Type": "application/json"}}
        body = rec.get("response_body")
        if isinstance(body, (dict, list)):
            resp["jsonBody"] = body
        elif body is not None:
            resp["body"] = body
            resp["headers"]["Content-Type"] = "text/plain"
        mappings.append((p.name, {"name": f"call {rec['id']:03d} {rec['op']} {rec.get('note') or ''}".strip(),
                                  "request": req, "response": resp}))
    # одинаковые запросы с разными ответами (201, затем 409) → сценарий WireMock по порядку вызовов
    groups: dict[str, list] = {}
    for name, m in mappings:
        groups.setdefault(json.dumps(m["request"], sort_keys=True), []).append(m)
    for seq in groups.values():
        if len(seq) > 1:
            scen = "seq-" + seq[0]["name"].split()[1]
            for i, m in enumerate(seq):
                m["scenarioName"] = scen
                m["requiredScenarioState"] = "Started" if i == 0 else f"step-{i + 1}"
                if i < len(seq) - 1:
                    m["newScenarioState"] = f"step-{i + 2}"
    for name, m in mappings:
        (h / "wiremock" / "mappings" / name).write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    n = len(mappings)
    (h / "README.md").write_text(
        "# Пакет для кодогенерации\n\n"
        "- `07-proposal.md` — решение: что, в каком порядке и как обрабатывать ошибки.\n"
        "- `openapi-subset.json` — только нужные операции. Клиент и DTO генерировать openapi-generator, "
        "а не руками/LLM.\n"
        "- `cards/` — детали по каждой операции (поведение, ошибки, результаты проб).\n"
        "- `wiremock/mappings/` — реальные ответы стенда для интеграционных тестов. Секреты замаскированы. "
        "Повторы одного запроса с разными ответами связаны сценарием (scenarioName) в порядке вызовов.\n",
        encoding="utf-8")
    print(f"пакет: {h.relative_to(cfg['_root'])} — операций в спеке: {len(ops) - len(missing)}, "
          f"wiremock-маппингов: {n}")
    if missing:
        print("НЕ НАЙДЕНЫ в спеке: " + ", ".join(missing))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("slug")
    p = sub.add_parser("use"); p.add_argument("slug")
    sub.add_parser("status")
    p = sub.add_parser("check"); p.add_argument("phase", nargs="?")
    p = sub.add_parser("new"); p.add_argument("kind"); p.add_argument("name", nargs="?")
    p = sub.add_parser("bundle"); p.add_argument("--force", action="store_true")
    args = ap.parse_args()
    cfg = hlib.load_config()
    {"init": cmd_init, "use": cmd_use, "status": cmd_status, "check": cmd_check,
     "new": cmd_new, "bundle": cmd_bundle}[args.cmd](cfg, args)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # вывод обрезан через | head — это нормально
        sys.exit(0)
