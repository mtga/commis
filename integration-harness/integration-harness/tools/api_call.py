#!/usr/bin/env python3
"""Безопасные вызовы тестового стенда. Модель никогда не видит токен и не пишет curl сама.

  python tools/api_call.py token                       # проверить получение токена (токен не печатается)
  python tools/api_call.py spec                        # скачать swagger → spec/openapi.json
  python tools/api_call.py op getOrder -p id=42        # вызов по operationId (путь и метод — из спеки)
  python tools/api_call.py op searchOrders -q status=NEW -q limit=5 --note "H1: фильтр по статусу"
  python tools/api_call.py op createOrder --body @body.json --note "H2: 409 на дубль"
  python tools/api_call.py op createOrder --example    # тело-пример из схемы (для проверки валидации)
  python tools/api_call.py raw GET /actuator/info
  python tools/api_call.py show 3 [--field data.items.0]   # посмотреть сохранённый вызов

Каждый вызов сохраняется целиком в calls/NNN-<op>.json, в stdout — статус и сжатое превью.
Изменяющие методы запрещены, пока человек не добавит их в [safety].allow в harness.toml.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import hlib

SECRET_HEADERS = {"authorization", "cookie", "set-cookie", "x-api-key", "proxy-authorization"}
SHOW_HEADERS = ("content-type", "location", "retry-after", "x-request-id", "x-correlation-id",
                "x-ratelimit-remaining", "etag", "idempotency-key")


# ---------- токен ----------

def token_cache_path(cfg) -> Path:
    d = cfg["_root"] / ".harness"
    d.mkdir(exist_ok=True)
    return d / "token.json"


def dig(obj, dotted: str):
    for part in dotted.split("."):
        if isinstance(obj, list) and part.isdigit():
            obj = obj[int(part)]
        elif isinstance(obj, dict):
            obj = obj[part]
        else:
            raise KeyError(part)
    return obj


def fetch_token(cfg, force: bool = False) -> str | None:
    auth = cfg["auth"]
    cmd = auth.get("token_cmd")
    if not cmd:
        return None
    cache = token_cache_path(cfg)
    if not force and cache.exists():
        try:
            c = json.loads(cache.read_text())
            if c.get("exp", 0) > time.time():
                return c["token"]
        except (ValueError, KeyError):
            pass
    try:
        res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        hlib.die("token_cmd не ответил за 60 с")
    if res.returncode != 0:
        hlib.die(f"token_cmd завершился с кодом {res.returncode}: {res.stderr.strip()[:300]}")
    out = res.stdout.strip()
    ttl = int(auth.get("ttl_s", 300))
    field = auth.get("token_field", "")
    if field:
        try:
            data = json.loads(out)
            token = str(dig(data, field))
        except (ValueError, KeyError, IndexError, TypeError):
            hlib.die(f"не удалось взять поле '{field}' из ответа token_cmd (ответ не JSON или поля нет)")
        if isinstance(data, dict) and str(data.get("expires_in", "")).isdigit():
            ttl = min(ttl, int(data["expires_in"]) - 30) if auth.get("ttl_s") else int(data["expires_in"]) - 30
    else:
        token = out
    if not token:
        hlib.die("token_cmd вернул пустой токен")
    cache.write_text(json.dumps({"token": token, "exp": time.time() + max(ttl, 10)}))
    os.chmod(cache, stat.S_IRUSR | stat.S_IWUSR)
    return token


def auth_headers(cfg, token: str | None) -> dict:
    if not token:
        return {}
    a = cfg["auth"]
    scheme = a.get("scheme", "Bearer")
    return {a.get("header", "Authorization"): f"{scheme} {token}".strip()}


# ---------- безопасность ----------

def check_allowed(cfg, method: str, path_tmpl: str, op_id: str | None, url: str) -> None:
    s = cfg["safety"]
    host = urllib.parse.urlparse(url).hostname or ""
    rx = s.get("forbidden_host_regex")
    if rx and re.search(rx, host, re.I):
        hlib.die(f"хост '{host}' запрещён правилом forbidden_host_regex — это не тестовый стенд?", 3)
    allowed = [m.upper() for m in s.get("allowed_methods", ["GET", "HEAD", "OPTIONS"])]
    if method in allowed:
        return
    allow = s.get("allow", [])
    if (op_id and op_id in allow) or f"{method} {path_tmpl}" in allow:
        return
    hlib.die(
        f"метод {method} {path_tmpl}{' (' + op_id + ')' if op_id else ''} не разрешён. "
        f"Это решение человека: он может добавить '{op_id or method + ' ' + path_tmpl}' в [safety].allow "
        f"в harness.toml. НЕ меняйте конфиг сами — отметьте пробу как пропущенную.", 3)


# ---------- сохранение ----------

def calls_dir(tdir: Path) -> Path:
    d = tdir / "calls"
    d.mkdir(exist_ok=True)
    return d


def next_call_id(tdir: Path) -> int:
    ids = [int(m.group(1)) for p in calls_dir(tdir).glob("*.json") if (m := re.match(r"(\d+)-", p.name))]
    return max(ids, default=0) + 1


def mask(obj, secrets: list[str]):
    text = json.dumps(obj, ensure_ascii=False)
    for s in secrets:
        if s and len(s) >= 6:
            text = text.replace(s, "***")
    return json.loads(text)


def safe_headers(h: dict) -> dict:
    return {k: ("***" if k.lower() in SECRET_HEADERS else v) for k, v in h.items()}


# ---------- HTTP ----------

def ssl_ctx(cfg):
    st = cfg["stand"]
    if st.get("ca_file"):
        return ssl.create_default_context(cafile=st["ca_file"])
    if st.get("verify_tls", True) is False:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


def http(cfg, method: str, url: str, headers: dict, body: bytes | None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=float(cfg["stand"].get("timeout_s", 30)),
                                    context=ssl_ctx(cfg)) as r:
            return r.status, dict(r.headers), r.read(), int((time.time() - t0) * 1000), None
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() or b"", int((time.time() - t0) * 1000), None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return None, {}, b"", int((time.time() - t0) * 1000), str(getattr(e, "reason", e))


def build_url(cfg, path: str, query: list[tuple[str, str]]) -> str:
    base = cfg["stand"].get("base_url", "").rstrip("/")
    if not base:
        hlib.die("не задан [stand].base_url в harness.toml")
    url = path if path.startswith("http") else base + "/" + path.lstrip("/")
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    return url


def parse_kv(items: list[str] | None, sep: str = "=") -> list[tuple[str, str]]:
    out = []
    for it in items or []:
        if sep not in it:
            hlib.die(f"ожидалось имя{sep}значение, получено '{it}'")
        k, v = it.split(sep, 1)
        out.append((k.strip(), v.strip()))
    return out


def read_body(arg: str | None) -> tuple[bytes | None, object]:
    if arg is None:
        return None, None
    text = Path(arg[1:]).read_text(encoding="utf-8") if arg.startswith("@") else arg
    try:
        obj = json.loads(text)
    except ValueError:
        hlib.die("тело запроса — невалидный JSON")
    return json.dumps(obj, ensure_ascii=False).encode("utf-8"), obj


def do_call(cfg, tdir: Path, method: str, path_tmpl: str, path_real: str, query, extra_headers,
            body_bytes, body_obj, op_id: str | None, note: str | None, use_auth: bool = True) -> int:
    url = build_url(cfg, path_real, query)
    check_allowed(cfg, method, path_tmpl, op_id, url)
    token = fetch_token(cfg) if use_auth else None
    headers = {"Accept": "application/json", **dict(cfg["stand"].get("headers", {}))}
    if body_bytes is not None:
        headers["Content-Type"] = "application/json"
    headers.update(dict(extra_headers))
    headers.update(auth_headers(cfg, token))

    status, rh, raw, ms, err = http(cfg, method, url, headers, body_bytes)
    if status == 401 and token:  # токен протух раньше TTL — обновить один раз
        token = fetch_token(cfg, force=True)
        headers.update(auth_headers(cfg, token))
        status, rh, raw, ms, err = http(cfg, method, url, headers, body_bytes)

    text = raw.decode("utf-8", errors="replace")
    try:
        resp_body = json.loads(text) if text.strip() else None
        is_json = True
    except ValueError:
        resp_body, is_json = text, False

    cid = next_call_id(tdir)
    name = f"{cid:03d}-{re.sub(r'[^A-Za-z0-9_.-]+', '_', op_id or method + '_' + path_tmpl).strip('_')[:60]}.json"
    record = {
        "id": cid, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": op_id, "note": note,
        "method": method, "path_template": path_tmpl, "url": url,
        "request_headers": safe_headers(headers), "request_body": body_obj,
        "status": status, "error": err, "duration_ms": ms,
        "response_headers": safe_headers(rh), "response_body": resp_body,
    }
    record = mask(record, [token or ""])
    out = calls_dir(tdir) / name
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    rel = out.relative_to(cfg["_root"])
    print(f"call {cid:03d} | {method} {path_tmpl} → {status if status else 'ОШИБКА СЕТИ'} ({ms} мс) | [call:{cid:03d}] {rel}")
    if err:
        print(f"ошибка: {err}")
    low = {k.lower(): v for k, v in rh.items()}
    hs = [f"{h}: {low[h]}" for h in SHOW_HEADERS if h in low]
    if hs:
        print("заголовки: " + "; ".join(hs))
    preview_body(cfg, resp_body, is_json)
    return 0 if status and status < 500 else 1


def preview_body(cfg, body, is_json: bool) -> None:
    lim = int(cfg["safety"].get("max_preview_bytes", 2000))
    if body is None:
        print("(пустое тело)")
        return
    if is_json:
        txt = json.dumps(hlib.shrink_json(body), ensure_ascii=False, indent=2)
    else:
        txt = str(body)
    print(hlib.clip(txt, lim, "полный ответ в файле вызова"))


# ---------- подкоманды ----------

def cmd_token(cfg, tdir, args) -> int:
    t = fetch_token(cfg, force=True)
    if not t:
        print("token_cmd не задан — запросы идут без авторизации")
        return 0
    exp = json.loads(token_cache_path(cfg).read_text())["exp"]
    print(f"токен получен (длина {len(t)}), действителен ещё ~{int(exp - time.time())} с")
    return 0


def cmd_spec(cfg, tdir, args) -> int:
    st = cfg["stand"]
    url = build_url(cfg, st.get("spec_path", "/v3/api-docs"), [])
    token = fetch_token(cfg) if st.get("spec_auth", True) else None
    status, _, raw, ms, err = http(cfg, "GET", url, {"Accept": "application/json", **auth_headers(cfg, token)}, None)
    if err or status != 200:
        hlib.die(f"не удалось скачать спеку {url}: {err or status} {raw[:300]!r}")
    text = raw.decode("utf-8")
    try:
        spec = json.loads(text)
    except ValueError:
        try:
            import yaml  # type: ignore
            spec = yaml.safe_load(text)
        except ImportError:
            hlib.die("спека пришла в YAML, установите PyYAML")
    d = tdir / "spec"
    d.mkdir(exist_ok=True)
    (d / "openapi.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    info = spec.get("info") or {}
    n = sum(1 for _ in hlib.iter_ops(spec))
    print(f"спека сохранена: spec/openapi.json ({len(raw)} байт, {ms} мс)")
    print(f"API: {info.get('title', '?')} v{info.get('version', '?')}, операций: {n}")
    print("дальше: python tools/spec_index.py")
    return 0


def cmd_op(cfg, tdir, args) -> int:
    spec = hlib.load_spec(tdir)
    found = hlib.find_op(spec, args.op_id)
    if not found:
        hlib.die(f"операция '{args.op_id}' не найдена в спеке. Поиск: python tools/spec_index.py --grep <слово>")
    oid, method, path, op, item = found
    pparams = dict(parse_kv(args.path_param))
    needed = re.findall(r"{([^}]+)}", path)
    miss = [n for n in needed if n not in pparams]
    if miss:
        hlib.die(f"не заданы path-параметры: {', '.join(miss)} (используйте -p {miss[0]}=...)")
    real = path
    for n in needed:
        real = real.replace("{" + n + "}", urllib.parse.quote(str(pparams[n]), safe=""))
    # сервер-префикс из спеки (servers[0].url или basePath), если base_url его не содержит
    prefix = ""
    if hlib.is_v2(spec):
        prefix = spec.get("basePath", "") or ""
    elif spec.get("servers"):
        srv = spec["servers"][0].get("url", "")
        prefix = urllib.parse.urlparse(srv).path if srv else ""
    base_path = urllib.parse.urlparse(cfg["stand"].get("base_url", "")).path
    if prefix and prefix != "/" and not base_path.rstrip("/").endswith(prefix.rstrip("/")):
        real = prefix.rstrip("/") + real
    body_bytes, body_obj = read_body(args.body)
    if args.example and body_bytes is None:
        import spec_op
        r = spec_op.Renderer(spec, 6)
        v2 = hlib.is_v2(spec)
        sch = None
        if v2:
            bp = [p for p in spec_op.collect_params(spec, op, item) if p.get("in") == "body"]
            sch = bp[0].get("schema") if bp else None
        else:
            rb = hlib.deref(spec, op.get("requestBody")) or {}
            content = rb.get("content") or {}
            mt = next((m for m in content if "json" in m), None)
            sch = (content.get(mt) or {}).get("schema") if mt else None
        if sch is None:
            hlib.die("у операции нет JSON-тела — --example не нужен")
        body_obj = r.example(sch)
        body_bytes = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
    return do_call(cfg, tdir, method, path, real, parse_kv(args.query), parse_kv(args.header, ":"),
                   body_bytes, body_obj, oid, args.note)


def cmd_raw(cfg, tdir, args) -> int:
    body_bytes, body_obj = read_body(args.body)
    return do_call(cfg, tdir, args.method.upper(), args.path, args.path, parse_kv(args.query),
                   parse_kv(args.header, ":"), body_bytes, body_obj, None, args.note, not args.no_auth)


def cmd_show(cfg, tdir, args) -> int:
    pref = f"{int(args.id):03d}-"
    files = [p for p in calls_dir(tdir).glob(pref + "*.json")]
    if not files:
        hlib.die(f"вызов {args.id} не найден")
    rec = json.loads(files[0].read_text(encoding="utf-8"))
    print(f"call {rec['id']:03d} | {rec['method']} {rec['path_template']} → {rec['status']} | op={rec['op']} | note={rec['note']}")
    body = rec.get("response_body")
    if args.field:
        try:
            body = dig(body, args.field)
        except (KeyError, IndexError, TypeError, ValueError):
            hlib.die(f"поле '{args.field}' не найдено в ответе")
    if args.request:
        print("запрос: " + json.dumps(rec.get("request_body"), ensure_ascii=False)[:1500])
    lim = 20000 if args.full else int(cfg["safety"].get("max_preview_bytes", 2000))
    txt = json.dumps(body if args.full else hlib.shrink_json(body), ensure_ascii=False, indent=2)
    print(hlib.clip(txt, lim))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("token")
    sub.add_parser("spec")

    def common(p):
        p.add_argument("-q", "--query", action="append", help="query-параметр имя=значение")
        p.add_argument("-H", "--header", action="append", help="заголовок Имя:значение")
        p.add_argument("--body", help="JSON-строка или @файл.json")
        p.add_argument("--note", help="какую гипотезу проверяет вызов (H1, H2…)")

    p = sub.add_parser("op")
    p.add_argument("op_id")
    p.add_argument("-p", "--path-param", action="append", help="path-параметр имя=значение")
    p.add_argument("--example", action="store_true", help="тело-пример, сгенерированное из схемы")
    common(p)
    p = sub.add_parser("raw")
    p.add_argument("method")
    p.add_argument("path")
    p.add_argument("--no-auth", action="store_true")
    common(p)
    p = sub.add_parser("show")
    p.add_argument("id")
    p.add_argument("--field", help="путь через точку: data.items.0.id")
    p.add_argument("--full", action="store_true")
    p.add_argument("--request", action="store_true", help="показать и тело запроса")
    args = ap.parse_args()

    cfg = hlib.load_config()
    tdir = None if args.cmd == "token" else hlib.task_dir(cfg, args.task)
    fn = {"token": cmd_token, "spec": cmd_spec, "op": cmd_op, "raw": cmd_raw, "show": cmd_show}[args.cmd]
    sys.exit(fn(cfg, tdir, args))


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:  # вывод обрезан через | head — это нормально
        sys.exit(0)
