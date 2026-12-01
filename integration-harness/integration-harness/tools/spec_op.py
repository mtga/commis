#!/usr/bin/env python3
"""Компактная карточка одной операции из спеки: параметры, тело, ответы, пример тела.

$ref раскрываются с ограничением глубины, циклы помечаются. Вывод в stdout (markdown).

  python tools/spec_op.py createOrder
  python tools/spec_op.py createOrder --depth 4
  python tools/spec_op.py --expand OrderItem      # раскрыть одну схему из components
  python tools/spec_op.py createOrder --save      # ещё и сохранить в spec/ops/<opId>.md

Обозначения: поле* — обязательное; ? — nullable; «→ Имя (не раскрыт)» — увеличьте --depth
или вызовите --expand Имя.
"""
from __future__ import annotations

import argparse
import sys
import json
import re

import hlib

DESC_MAX = 90


def short(s: str | None, n: int = DESC_MAX) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


class Renderer:
    def __init__(self, spec: dict, max_depth: int):
        self.spec = spec
        self.max_depth = max_depth
        self.collapsed: set[str] = set()

    # ----- слияние allOf -----
    def merge_all_of(self, s: dict, seen: frozenset) -> dict:
        merged: dict = {"type": "object", "properties": {}, "required": []}
        for part in s.get("allOf", []):
            name = None
            if "$ref" in part:
                name = hlib.ref_name(part["$ref"])
                if name in seen:
                    continue
                part = hlib.resolve_ref(self.spec, part["$ref"]) or {}
            if "allOf" in part:
                part = self.merge_all_of(part, seen | ({name} if name else set()))
            merged["properties"].update(part.get("properties") or {})
            merged["required"] += part.get("required") or []
            for k in ("description", "discriminator", "additionalProperties"):
                if k in part and k not in merged:
                    merged[k] = part[k]
        for k, v in s.items():
            if k == "allOf":
                continue
            if k == "properties":
                merged["properties"].update(v)
            elif k == "required":
                merged["required"] += v
            else:
                merged[k] = v
        return merged

    # ----- рендер схемы в строки с относительными отступами -----
    def render(self, s, depth: int = 0, seen: frozenset = frozenset(), title: str | None = None) -> list[str]:
        if not isinstance(s, dict) or not s:
            return ["any"]
        if "$ref" in s:
            name = hlib.ref_name(s["$ref"])
            if name in seen:
                return [f"→ {name} (цикл)"]
            if depth >= self.max_depth:
                self.collapsed.add(name)
                return [f"→ {name} (не раскрыт)"]
            target = hlib.resolve_ref(self.spec, s["$ref"])
            if target is None:
                return [f"→ {name} (ссылка не найдена)"]
            return self.render(target, depth, seen | {name}, title=name)
        if "allOf" in s:
            if len(s["allOf"]) == 1 and not s.get("properties"):
                return self.render(s["allOf"][0], depth, seen, title)
            return self.render(self.merge_all_of(s, seen), depth, seen, title)
        for key in ("oneOf", "anyOf"):
            if key in s:
                out = [f"{title + ' ' if title else ''}{key}:"]
                disc = s.get("discriminator")
                if isinstance(disc, dict) and disc.get("propertyName"):
                    out[0] += f" (discriminator: {disc['propertyName']})"
                for v in s[key]:
                    sub = self.render(v, depth + 1, seen)
                    out.append("  | " + sub[0])
                    out.extend("    " + x for x in sub[1:])
                return out

        t = s.get("type")
        if isinstance(t, list):  # OpenAPI 3.1: type: [string, "null"]
            nullable = "null" in t
            t = next((x for x in t if x != "null"), None)
        else:
            nullable = bool(s.get("nullable") or s.get("x-nullable"))
        q = "?" if nullable else ""

        if t == "array" or "items" in s:
            sub = self.render(s.get("items"), depth + 1, seen)
            lim = []
            if "minItems" in s:
                lim.append(f"min={s['minItems']}")
            if "maxItems" in s:
                lim.append(f"max={s['maxItems']}")
            sub = list(sub)
            sub[0] = "[ " + sub[0]
            sub[-1] = sub[-1] + " ]" + q + ((" " + " ".join(lim)) if lim else "")
            return sub

        props = s.get("properties")
        if t == "object" or props is not None or "additionalProperties" in s:
            if not props:
                ap = s.get("additionalProperties")
                if isinstance(ap, dict):
                    sub = self.render(ap, depth + 1, seen)
                    sub = list(sub)
                    sub[0] = "map<string, " + sub[0]
                    sub[-1] += ">" + q
                    return sub
                return [f"{title + ' ' if title else ''}object{q}"]
            req = set(s.get("required") or [])
            out = [f"{title + ' ' if title else ''}{{{q}"]
            for name, ps in props.items():
                sub = self.render(ps, depth + 1, seen)
                desc = ""
                if isinstance(ps, dict) and ps.get("description"):
                    desc = "  — " + short(ps["description"])
                ro = " [readOnly]" if isinstance(ps, dict) and ps.get("readOnly") else ""
                wo = " [writeOnly]" if isinstance(ps, dict) and ps.get("writeOnly") else ""
                out.append(f"  {name}{'*' if name in req else ''}: {sub[0]}{ro}{wo}{desc if len(sub) == 1 else ''}")
                out.extend("  " + x for x in sub[1:])
            out.append("}")
            return out

        # примитив
        base = t or "any"
        if s.get("format"):
            base += f"({s['format']})"
        attrs = []
        if "enum" in s:
            vals = ",".join(str(v) for v in s["enum"][:15])
            if len(s["enum"]) > 15:
                vals += f",…+{len(s['enum']) - 15}"
            base = f"enum[{vals}]"
        for k, lbl in (("minimum", "min"), ("maximum", "max"), ("minLength", "minLen"),
                       ("maxLength", "maxLen"), ("pattern", "pattern"), ("default", "default")):
            if k in s:
                attrs.append(f"{lbl}={s[k]}")
        return [base + q + ((" " + " ".join(attrs)) if attrs else "")]

    # ----- генерация примера -----
    def example(self, s, depth: int = 0, seen: frozenset = frozenset()):
        if not isinstance(s, dict):
            return None
        if "example" in s:
            return s["example"]
        if "$ref" in s:
            name = hlib.ref_name(s["$ref"])
            if name in seen or depth > 6:
                return None
            return self.example(hlib.resolve_ref(self.spec, s["$ref"]) or {}, depth, seen | {name})
        if "default" in s:
            return s["default"]
        if "enum" in s and s["enum"]:
            return s["enum"][0]
        if "allOf" in s:
            return self.example(self.merge_all_of(s, seen), depth, seen)
        for key in ("oneOf", "anyOf"):
            if s.get(key):
                return self.example(s[key][0], depth + 1, seen)
        t = s.get("type")
        if isinstance(t, list):
            t = next((x for x in t if x != "null"), None)
        if t == "array" or "items" in s:
            item = self.example(s.get("items"), depth + 1, seen)
            return [] if item is None else [item]
        if t == "object" or "properties" in s:
            out = {}
            for name, ps in (s.get("properties") or {}).items():
                if isinstance(ps, dict) and ps.get("readOnly"):
                    continue
                v = self.example(ps, depth + 1, seen)
                if v is not None:
                    out[name] = v
            return out
        fmt = s.get("format", "")
        if t == "string":
            return {
                "date-time": "2026-01-01T00:00:00Z", "date": "2026-01-01",
                "uuid": "00000000-0000-0000-0000-000000000000", "email": "user@example.com",
                "uri": "https://example.com", "byte": "AA==",
            }.get(fmt, "string")
        if t == "integer":
            return int(s.get("minimum", 0))
        if t == "number":
            return float(s.get("minimum", 0))
        if t == "boolean":
            return False
        return None


def collect_params(spec: dict, op: dict, item: dict) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for p in (item.get("parameters") or []) + (op.get("parameters") or []):
        p = hlib.deref(spec, p)
        if isinstance(p, dict):
            merged[(p.get("name"), p.get("in"))] = p
    return list(merged.values())


def op_card(spec: dict, op_id: str, depth: int, with_example: bool) -> str:
    found = hlib.find_op(spec, op_id)
    if not found:
        hint = [o[0] for o in hlib.iter_ops(spec) if op_id.lower() in o[0].lower()][:10]
        hlib.die(f"операция '{op_id}' не найдена." + (f" Похожие: {', '.join(hint)}" if hint else
                                                      " Ищите: python tools/spec_index.py --grep <слово>"))
    oid, method, path, op, item = found
    r = Renderer(spec, depth)
    v2 = hlib.is_v2(spec)
    L: list[str] = [f"## {oid} — {method} {path}", ""]
    if op.get("deprecated"):
        L.append("**DEPRECATED**")
    if op.get("summary"):
        L.append(f"Кратко: {short(op['summary'], 200)}")
    if op.get("description"):
        L.append(f"Описание: {short(op['description'], 500)}")
    L.append(f"Теги: {', '.join(op.get('tags') or ['—'])}")
    sec = op.get("security", spec.get("security"))
    if sec is not None:
        names = sorted({k for req in sec for k in req}) if sec else []
        L.append(f"Безопасность: {', '.join(names) if names else 'не требуется (security: [])'}")
    L.append("")

    params = collect_params(spec, op, item)
    body_schema = None
    body_media = []
    non_body = [p for p in params if p.get("in") != "body"]
    if non_body:
        L.append("### Параметры")
        for p in non_body:
            sch = p.get("schema") if not v2 else {k: p[k] for k in p if k in (
                "type", "format", "enum", "items", "minimum", "maximum", "default", "pattern")}
            typ = " ".join(r.render(sch, 1))
            req = "*" if p.get("required") else ""
            L.append(f"- {p.get('in')} `{p.get('name')}`{req}: {typ}"
                     + (f" — {short(p['description'])}" if p.get("description") else ""))
        L.append("")

    if v2:
        bp = [p for p in params if p.get("in") == "body"]
        if bp:
            body_schema = bp[0].get("schema")
            body_media = op.get("consumes") or spec.get("consumes") or ["application/json"]
            body_req = bp[0].get("required", False)
    else:
        rb = hlib.deref(spec, op.get("requestBody"))
        if isinstance(rb, dict):
            content = rb.get("content") or {}
            body_media = list(content)
            mt = next((m for m in body_media if "json" in m), body_media[0] if body_media else None)
            body_schema = (content.get(mt) or {}).get("schema") if mt else None
            body_req = rb.get("required", False)
    if body_schema is not None:
        L.append(f"### Тело запроса ({', '.join(body_media)}){' — обязательно' if body_req else ''}")
        L.append("```")
        L.extend(r.render(body_schema))
        L.append("```")
        L.append("")

    L.append("### Ответы")
    for code, resp in (op.get("responses") or {}).items():
        resp = hlib.deref(spec, resp)
        if not isinstance(resp, dict):
            continue
        if v2:
            sch, media = resp.get("schema"), (op.get("produces") or spec.get("produces") or [])
        else:
            content = resp.get("content") or {}
            media = list(content)
            mt = next((m for m in media if "json" in m), media[0] if media else None)
            sch = (content.get(mt) or {}).get("schema") if mt else None
        head = f"- **{code}** {short(resp.get('description'), 120)}"
        if sch is None:
            L.append(head + " (без тела)")
            continue
        lines = r.render(sch)
        if len(lines) == 1:
            L.append(head + f": `{lines[0]}`")
        else:
            L.append(head)
            L.append("```")
            L.extend(lines)
            L.append("```")
    L.append("")

    if with_example and body_schema is not None:
        ex = r.example(body_schema)
        if ex is not None:
            L.append("### Пример тела (сгенерирован из схемы — заменить значения на осмысленные)")
            L.append("```json")
            L.append(json.dumps(ex, ensure_ascii=False, indent=2))
            L.append("```")
            L.append("")

    if r.collapsed:
        L.append("Не раскрыты (глубина): " + ", ".join(sorted(r.collapsed))
                 + " — используйте --expand <Имя> или --depth N")
    return "\n".join(L)


def expand_schema(spec: dict, name: str, depth: int) -> str:
    root = "#/definitions/" if hlib.is_v2(spec) else "#/components/schemas/"
    target = hlib.resolve_ref(spec, root + name)
    if target is None:
        hlib.die(f"схема '{name}' не найдена в {root}")
    r = Renderer(spec, depth)
    lines = ["```"] + r.render(target, 0, frozenset({name}), title=name) + ["```"]
    if r.collapsed:
        lines.append("Не раскрыты: " + ", ".join(sorted(r.collapsed)))
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("op_id", nargs="?")
    ap.add_argument("--task")
    ap.add_argument("--depth", type=int, default=3)
    ap.add_argument("--expand", help="раскрыть схему из components/definitions по имени")
    ap.add_argument("--no-example", action="store_true")
    ap.add_argument("--save", action="store_true", help="сохранить в spec/ops/<opId>.md")
    ap.add_argument("--max-lines", type=int, default=250)
    args = ap.parse_args()

    cfg = hlib.load_config()
    tdir = hlib.task_dir(cfg, args.task)
    spec = hlib.load_spec(tdir)

    if args.expand:
        text = expand_schema(spec, args.expand, args.depth)
    elif args.op_id:
        text = op_card(spec, args.op_id, args.depth, not args.no_example)
    else:
        hlib.die("укажите operationId или --expand <Схема>")

    if args.save and args.op_id:
        d = tdir / "spec" / "ops"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{args.op_id}.md").write_text(text, encoding="utf-8")

    lines = text.splitlines()
    if len(lines) > args.max_lines:
        lines = lines[: args.max_lines] + [
            f"… [обрезано: {len(text.splitlines())} строк; уменьшите --depth или используйте --save и читайте файл частями]"]
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # вывод обрезан через | head — это нормально
        sys.exit(0)
