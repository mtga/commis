"""Общие функции харнеса: конфиг, рабочая папка задачи, загрузка спеки, поиск операций.

Только стандартная библиотека (Python 3.11+). YAML-спека читается, если установлен PyYAML.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path

CONFIG_NAME = "harness.toml"
HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def die(msg: str, code: int = 2) -> None:
    print(f"ОШИБКА: {msg}", file=sys.stderr)
    sys.exit(code)


# ---------- проект и конфиг ----------

def project_root() -> Path:
    """Ищет harness.toml вверх от текущей папки (или берёт HARNESS_ROOT)."""
    env = os.environ.get("HARNESS_ROOT")
    if env:
        return Path(env).resolve()
    p = Path.cwd().resolve()
    for d in (p, *p.parents):
        if (d / CONFIG_NAME).exists():
            return d
    die(f"не найден {CONFIG_NAME} в {p} и выше. Скопируйте harness.example.toml в {CONFIG_NAME}.")
    raise SystemExit  # для типизатора


def load_config() -> dict:
    root = project_root()
    with open(root / CONFIG_NAME, "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("stand", {})
    cfg.setdefault("auth", {})
    cfg.setdefault("safety", {})
    cfg.setdefault("work", {})
    cfg.setdefault("code", {})
    cfg["_root"] = root
    return cfg


def work_base(cfg: dict) -> Path:
    return cfg["_root"] / cfg["work"].get("dir", "work")


def task_dir(cfg: dict, task: str | None = None) -> Path:
    """Папка текущей задачи: --task, HARNESS_TASK или work/.current."""
    base = work_base(cfg)
    task = task or os.environ.get("HARNESS_TASK")
    if not task:
        cur = base / ".current"
        if not cur.exists():
            die("нет текущей задачи. Выполните: python tools/harness.py init <slug>")
        task = cur.read_text(encoding="utf-8").strip()
    d = base / task
    if not d.exists():
        die(f"папка задачи {d} не существует")
    return d


# ---------- спека ----------

def load_spec_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml") or not text.lstrip().startswith("{"):
        try:
            import yaml  # type: ignore
        except ImportError:
            die("спека в YAML, а PyYAML не установлен: pip install pyyaml")
        return yaml.safe_load(text)
    return json.loads(text)


def spec_path(tdir: Path) -> Path:
    return tdir / "spec" / "openapi.json"


def load_spec(tdir: Path) -> dict:
    p = spec_path(tdir)
    if not p.exists():
        die(f"спека не скачана ({p}). Выполните: python tools/api_call.py spec")
    return load_spec_file(p)


def is_v2(spec: dict) -> bool:
    return str(spec.get("swagger", "")).startswith("2")


def make_op_id(method: str, path: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_")
    return f"{method.upper()}_{slug}" if slug else method.upper()


def iter_ops(spec: dict):
    """Отдаёт (operationId, METHOD, path, op_dict, path_item)."""
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for m in HTTP_METHODS:
            op = item.get(m)
            if isinstance(op, dict):
                oid = op.get("operationId") or make_op_id(m, path)
                yield oid, m.upper(), path, op, item


def find_op(spec: dict, op_id: str):
    for oid, m, p, op, item in iter_ops(spec):
        if oid == op_id:
            return oid, m, p, op, item
    # мягкий поиск без учёта регистра — частая ошибка слабой модели
    low = op_id.lower()
    cands = [o for o in iter_ops(spec) if o[0].lower() == low]
    if len(cands) == 1:
        return cands[0]
    return None


def resolve_ref(spec: dict, ref: str):
    if not ref.startswith("#/"):
        return None  # внешние $ref не поддерживаем
    node = spec
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def ref_name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def deref(spec: dict, obj, max_hops: int = 10):
    """Раскрывает цепочку $ref на верхнем уровне объекта (параметры, ответы)."""
    hops = 0
    while isinstance(obj, dict) and "$ref" in obj and hops < max_hops:
        nxt = resolve_ref(spec, obj["$ref"])
        if nxt is None:
            return obj
        obj = nxt
        hops += 1
    return obj


# ---------- утилиты вывода ----------

def shrink_json(obj, max_items: int = 2, max_str: int = 120, depth: int = 0, max_depth: int = 8):
    """Ужимает JSON для превью: массивы до max_items, длинные строки обрезаются."""
    if depth > max_depth:
        return "…"
    if isinstance(obj, dict):
        return {k: shrink_json(v, max_items, max_str, depth + 1, max_depth) for k, v in obj.items()}
    if isinstance(obj, list):
        head = [shrink_json(v, max_items, max_str, depth + 1, max_depth) for v in obj[:max_items]]
        if len(obj) > max_items:
            head.append(f"…(+{len(obj) - max_items} элементов)")
        return head
    if isinstance(obj, str) and len(obj) > max_str:
        return obj[:max_str] + f"…(+{len(obj) - max_str} симв.)"
    return obj


def clip(text: str, max_bytes: int, note: str = "") -> str:
    b = text.encode("utf-8")
    if len(b) <= max_bytes:
        return text
    cut = b[:max_bytes].decode("utf-8", errors="ignore")
    return cut + f"\n… [обрезано: {len(b)} байт всего{', ' + note if note else ''}]"
