#!/usr/bin/env bash
# Запуск Gradle для агента: полный лог — в файл, в вывод — только то, что нужно для исправления.
# Использование:
#   scripts/agent-gradle.sh test
#   scripts/agent-gradle.sh build
#   scripts/agent-gradle.sh test --tests 'com.example.OrderServiceTest'
set -u

LOG="build/agent-gradle.log"
MAX_ERRORS=15   # сколько ошибок компиляции показывать
MAX_TESTS=10    # сколько упавших тестов показывать

mkdir -p build
START_MARKER="build/.agent-gradle-start"
touch "$START_MARKER"

# 1. Сначала форматирование, чтобы агент не тратил на него итерации
if ! ./gradlew -q --console=plain spotlessApply >"$LOG" 2>&1; then
  echo "FAILED: spotlessApply. Полный лог: $LOG"
  tail -n 20 "$LOG"
  exit 1
fi

# 2. Основной запуск, весь вывод — в файл
./gradlew --console=plain --warning-mode=none "$@" >>"$LOG" 2>&1
code=$?

if [ "$code" -eq 0 ]; then
  echo "OK: gradle $*"
  exit 0
fi

echo "FAILED: gradle $* (exit $code). Полный лог: $LOG"
found=0

# 3. Ошибки компиляции Kotlin: строки вида "e: file:///.../Foo.kt:12:5 Unresolved reference"
errors=$(grep -E '^e: ' "$LOG" | sed -E "s#file://$PWD/##" | sort -u | head -n "$MAX_ERRORS")
if [ -n "$errors" ]; then
  echo
  echo "== Ошибки компиляции =="
  echo "$errors"
  found=1
fi

# 4. Упавшие тесты: берём из JUnit XML, только отчёты этого запуска
tests=$(python3 - "$START_MARKER" "$MAX_TESTS" <<'PY'
import glob, os, sys, xml.etree.ElementTree as ET

since = os.path.getmtime(sys.argv[1])
limit = int(sys.argv[2])
shown = total = 0

for path in glob.glob("**/build/test-results/**/*.xml", recursive=True):
    if os.path.getmtime(path) < since:
        continue
    for tc in ET.parse(path).getroot().iter("testcase"):
        for f in tc.findall("failure") + tc.findall("error"):
            total += 1
            if shown >= limit:
                continue
            shown += 1
            simple = tc.get("classname", "").rsplit(".", 1)[-1]
            msg = (f.get("message") or "").strip().splitlines()[:3]
            # первая строка стектрейса, указывающая на сам тест
            where = next((l.strip() for l in (f.text or "").splitlines()
                          if f"{simple}.kt:" in l or f"{simple}.java:" in l), "")
            print(f"- {simple} > {tc.get('name', '')}")
            for m in msg:
                print(f"    {m[:300]}")
            if where:
                print(f"    {where}")

if total > shown:
    print(f"... и ещё {total - shown} упавших тестов, подробности в build/reports/tests")
PY
)
if [ -n "$tests" ]; then
  echo
  echo "== Упавшие тесты =="
  echo "$tests"
  found=1
fi

# 5. Ничего не распознали (JaCoCo, detekt, Liquibase и т.п.) — блок "What went wrong" от Gradle
if [ "$found" -eq 0 ]; then
  echo
  awk '/^\* What went wrong:/{p=1} /^\* Try:/{p=0} p' "$LOG" | head -n 25
fi

exit "$code"
