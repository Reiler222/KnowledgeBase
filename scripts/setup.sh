#!/bin/sh
set -eu

fail() {
    printf 'Error: %s\n' "$1" >&2
    exit 1
}

system_packages=
case ${1:-} in
    --system-site-packages) system_packages=--system-site-packages ;;
    "") ;;
    *) fail "Uso: scripts/setup.sh [--system-site-packages]." ;;
esac
[ "$#" -le 1 ] || fail "Uso: scripts/setup.sh [--system-site-packages]."

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
cd "$root"
git_root=$(git rev-parse --show-toplevel 2>/dev/null) || fail "KnowledgeBase debe ser un repositorio Git."
[ "$git_root" = "$root" ] || fail "El instalador solo configura el repositorio de KnowledgeBase."
hooks_path=$(git config --get core.hooksPath) || {
    [ "$?" -eq 1 ] || fail "No se pudo consultar core.hooksPath."
    hooks_path=
}
if [ -n "$hooks_path" ] && [ "$hooks_path" != .githooks ]; then
    fail "Hay un core.hooksPath personalizado. Revisa esa configuración antes de instalar el hook."
fi
if [ -z "$hooks_path" ]; then
    default_hooks=$(git rev-parse --git-path hooks)
    for hook in "$default_hooks"/* "$default_hooks"/.[!.]* "$default_hooks"/..?*; do
        [ -f "$hook" ] || [ -L "$hook" ] || continue
        case "$hook" in
            *.sample) ;;
            *) fail "Hay hooks personalizados. Revisa cómo conservarlos antes de activar .githooks." ;;
        esac
    done
fi
[ ! -L .venv ] && [ ! -L .githooks ] && [ ! -L .githooks/pre-commit ] ||
    fail "No se pueden usar enlaces simbólicos para el entorno o el hook."
[ -f .githooks/pre-commit ] || fail "Falta .githooks/pre-commit."
base_python=${KNOWLEDGEBASE_PYTHON:-python3}
if ! "$base_python" -B -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    fail "Se requiere Python 3.10 o posterior."
fi
if [ ! -x .venv/bin/python ]; then
    if [ -n "$system_packages" ]; then
        "$base_python" -m venv "$system_packages" .venv || fail "No se pudo crear el entorno virtual."
    else
        "$base_python" -m venv .venv || fail "No se pudo crear el entorno virtual."
    fi
fi
if ! .venv/bin/python -B -c 'import yaml; assert yaml.__version__.split(".")[0] == "6"' 2>/dev/null; then
    .venv/bin/python -m pip install -r requirements.txt || fail "No se pudo instalar PyYAML en el entorno local."
fi
chmod +x .githooks/pre-commit || fail "No se pudo hacer ejecutable el hook."
local_path=$(git config --local --get core.hooksPath) || {
    [ "$?" -eq 1 ] || fail "No se pudo leer la configuración local de Git."
    local_path=
}
if [ "$local_path" != .githooks ]; then
    git config --local core.hooksPath .githooks || fail "No se pudo activar el hook en la configuración local de Git."
fi
.venv/bin/python -B scripts/knowledge.py doctor
