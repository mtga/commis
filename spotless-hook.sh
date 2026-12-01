#!/usr/bin/env bash
# PostToolUse-хук: после того как агент записал или отредактировал .kt/.kts файл,
# форматирует только этот файл через Spotless. Подходит для Qwen Code и Claude Code.
input=$(cat)
file=$(printf '%s' "$input" | jq -r '.tool_input.file_path // .tool_input.path // empty')

case "$file" in
  *.kt|*.kts) ;;
  *) exit 0 ;;
esac

cd "${QWEN_PROJECT_DIR:-${CLAUDE_PROJECT_DIR:-$PWD}}" || exit 0
case "$file" in
  /*) ;;
  *) file="$PWD/$file" ;;   # Spotless ждёт абсолютный путь
esac

# Ошибки форматирования не возвращаем агенту: их поймает agent-gradle.sh
./gradlew -q --console=plain spotlessApply "-PspotlessIdeHook=$file" >/dev/null 2>&1
exit 0
