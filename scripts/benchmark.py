#!/usr/bin/env python3
"""Mide flujos de KnowledgeBase sobre un repositorio sintético y desechable."""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-01-01"
TARGET = "knowledge/demo/tema/proyeccion.md"
IDENTIFIER = "knowledge.demo.proyeccion"
TODO = "projects/demo/TODO.md"
PHRASE = "La validación usa el marcador cuadrícula tardía."
BASELINE_FILES = ("knowledge.py", "pending.py", "records.py", "todo.py", "validate.py")
ENV = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def run(root, *command):
    result = subprocess.run(command, cwd=root, env=ENV, capture_output=True, text=True, encoding="utf-8", check=True)
    return result.stdout


def cli(root, *args, cwd=None):
    return run(cwd or root, sys.executable, "-B", str(root / "scripts/knowledge.py"), *args)


def put(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def document(identifier, title, kind, body):
    metadata = {"id": identifier, "title": title, "type": kind, "projects": ["demo"],
                "status": "active", "verification": "confirmed", "updated": DATE,
                "sources": [{"type": "test", "reference": "Datos sintéticos del benchmark"}]}
    return f"---\n{json.dumps(metadata, ensure_ascii=False)}\n---\n\n{body}\n"


def fixture(root, sources):
    root.mkdir()
    shutil.copytree(sources, root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    run(root, "git", "init", "-q")
    put(root, ".gitignore", ".pending/\n__pycache__/\n")
    config = {
        "version": 1,
        "scope": {"mode": "authorized-code-projects-only", "default_allow": False},
        "projects": {"demo": {"name": "Demo sintética", "enabled": True, "index_topics": ["tema"],
                              "repository": "example-user/demo"},
                     "otro": {"name": "Otro proyecto sintético", "enabled": True}},
        "retrieval": {"mode": "selective", "max_documents": 3, "max_chars": 6000, "reuse_session_context": True,
                      "automatic_full_context": False, "automatic_refresh": False, "allow_explicit_override": True,
                      "include_unverified": False, "include_pending": False},
        "acquisition": {"mode": "significant_milestones", "automatic_session_summary": False, "additional_llm_calls": False},
        "publication": {"minimum_interval_days": 7, "require_authorization": True, "automatic_commit": False,
                        "automatic_push": False, "automatic_pull_request": False, "max_open_pull_requests": 1,
                        "commits_per_batch": 1},
    }
    put(root, "config.yaml", json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    tasks = []
    for number in range(1, 21):
        tasks.append(f"- [ ] **DEMO-{number:02} — Alta: Verificar caso {number}.** "
                     + f"Medición {number}: reproducir el recorrido, comparar las salidas y documentar las diferencias. " * 2)
    tasks.append("- [x] **DEMO-21** Comprobar el flujo de archivado.\n"
                 "  Resumen: Se verificó el archivado sintético y se conservaron los datos de las tareas abiertas.\n"
                 "  Evidencia: Pruebas sobre una copia desechable.")
    put(root, TODO, document("project.demo.todo", "Tareas sintéticas", "todo", "# Tareas\n\n" + "\n".join(tasks)))
    body = "# Proyección\n\n## Contexto\n\n" + "\n".join(
        f"{number}. Entrada de contexto: descripción del sistema de coordenadas y sus ejemplos de referencia."
        for number in range(1, 35)
    ) + "\n\n## Validación\n\n" + PHRASE + "\n\n### Comprobación\n\nComparar la huella y el recorte."
    put(root, TARGET, document(IDENTIFIER, "Proyección de referencia", "knowledge", body))
    for project, candidate in (("demo", "demostracion"), ("otro", "alternativa")):
        proposal = "\n".join(f"Registro sintético {project} {number}: conservar esta decisión y sus comprobaciones."
                             for number in range(1, 23))
        cli(root, "pending", "add", "--id", candidate, "--project", project,
            "--target", f"knowledge/{project}/propuesta.md", "--title", "Nota sintética",
            "--text", proposal, "--source", "Prueba sintética", "--reason", "Medición local",
            "--verification", "confirmed")
    cli(root, "index")


class Measurement:
    def __init__(self):
        self.characters = self.documents = self.calls = self.repeated = 0
        self.lines = Counter()

    def record(self, output, documents=0):
        # Cuenta caracteres entregados al lector, incluidos encabezados, avisos,
        # índice y metadatos cuando la operación los muestra.
        self.characters += len(output)
        self.documents += documents
        self.calls += 1
        lines = Counter(line for line in output.splitlines() if line.strip())
        self.repeated += sum(len(line) * count for line, count in (self.lines & lines).items())
        self.lines |= lines
        return output

    def read(self, root, path):
        return self.record((root / path).read_text(encoding="utf-8"), 1)

    def command(self, root, *args, documents=0, cwd=None):
        return self.record(cli(root, *args, cwd=cwd), documents)


def measure(root, improved):
    result = {}
    def get(name):
        measurement = Measurement()
        result[name] = measurement
        return measurement

    tasks = get("Localizar y leer una tarea")
    if improved:
        listing = tasks.command(root, "todo", "list", "--project", "demo", documents=1)
        assert "DEMO-02" in listing and "Medición 2" not in listing
        target = tasks.command(root, "todo", "show", "--project", "demo", "--id", "DEMO-02", documents=1)
    else:
        target = tasks.read(root, TODO)
    assert "Medición 2" in target

    note = get("Leer una sección conocida")
    args = ("--section", "Validación") if improved else ()
    assert PHRASE in note.command(root, "show", IDENTIFIER, "--project", "demo", *args, documents=1)

    search = get("Buscar una coincidencia tardía")
    args = ("--excerpt",) if improved else ()
    assert PHRASE in search.command(root, "search", "cuadrícula tardía", "--project", "demo", *args, documents=1)

    moc = get("Navegar por los índices MOC")
    # Misma ruta en ambas versiones para separar navegación de extracción.
    for path in ("INDEX.md", "projects/demo/INDEX.md", "knowledge/demo/tema/INDEX.md"):
        moc.read(root, path)
    assert PHRASE in moc.command(root, "show", IDENTIFIER, "--project", "demo",
                                 *(("--section", "Validación") if improved else ()), documents=1)

    pending = get("Localizar y revisar un candidato")
    args = ("--project", "demo") if improved else ()
    pending.command(root, "pending", "list", *args, documents=1)
    review = pending.command(root, "pending", "review", *args, documents=1 if improved else 2)
    assert "Registro sintético demo" in review
    assert ("Registro sintético otro" in review) == (not improved)

    for name, args, label in (
        ("Revisar y consolidar", ("pending", "consolidate", "--id", "demostracion"), "Huella del lote"),
        ("Revisar y archivar", ("todo", "archive", "--project", "demo", "--id", "DEMO-21"), "Huella del archivado"),
    ):
        record = get(name)
        preview = record.command(root, *args, "--dry-run", documents=1)
        digest = re.search(rf"{label}: ([a-f0-9]{{64}})", preview)[1]
        applied = record.command(root, *args, "--approve", digest, documents=0 if improved else 1)
        if improved:
            assert label not in applied
        elif label == "Huella del archivado":
            assert label in applied
    return result


def measure_scope(root, checkout, improved):
    results = {}
    for name, command, expected in (
        ("Leer una tarea por ID", ("todo", "show", "--id", "DEMO-02"), "Medición 2"),
        ("Consultar candidatos del proyecto", ("pending", "list"), "demostracion"),
        ("Leer una sección conocida", ("show", IDENTIFIER, "--section", "Validación"), PHRASE),
    ):
        measurement = results[name] = Measurement()
        scope = ()
        if not improved:
            project = measurement.command(root, "project", "resolve", "--path", ".", cwd=checkout).strip()
            assert project == "demo"
            scope = ("--project", project)
        output = measurement.command(root, *command, *scope, cwd=checkout, documents=1)
        assert expected in output
        assert "alternativa" not in output
    return results


def compare(scratch, base, repeats, scope=False):
    results = []
    for label, sources, improved in (("base", base, False), ("actual", ROOT / "scripts", True)):
        timings = []
        for iteration in range(repeats):
            root = scratch / f"{label}-{iteration}"
            fixture(root, sources)
            checkout = root.with_name(root.name + "-checkout")
            if scope:
                checkout.mkdir()
                run(checkout, "git", "init", "-q")
                run(checkout, "git", "remote", "add", "origin", "https://github.com/example-user/demo.git")
            start = time.perf_counter()
            measurements = measure_scope(root, checkout, improved) if scope else measure(root, improved)
            timings.append(time.perf_counter() - start)
        results.append((measurements, statistics.median(timings)))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-ref", required=True, help="revisión Git de referencia para el recorrido elegido")
    parser.add_argument("--scope", action="store_true", help="compara resolver por separado con el ámbito implícito")
    parser.add_argument("--repeats", type=int, default=3, help="repeticiones por versión para la mediana de tiempo")
    parser.add_argument("--details", action="store_true", help="añade cifras por recorrido y metodología")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats debe ser mayor que cero")
    try:
        with tempfile.TemporaryDirectory(prefix="benchmark-kb-") as temp:
            scratch = Path(temp)
            baseline = run(ROOT, "git", "rev-parse", "--verify", "--end-of-options", args.baseline_ref + "^{commit}").strip()
            base = scratch / "baseline"
            modules = BASELINE_FILES + (("paging.py",) if args.scope else ())
            for filename in modules:
                put(base, filename, run(ROOT, "git", "show", f"{baseline}:scripts/{filename}"))
            (before, before_seconds), (after, after_seconds) = compare(scratch, base, args.repeats, args.scope)
    except (subprocess.CalledProcessError, OSError):
        parser.exit(1, "No se pudo ejecutar el benchmark. Comprueba el intérprete, Git y la revisión de referencia.\n")
    mode = "Ámbito implícito" if args.scope else "Recuperación y lotes"
    print(f"{mode} · base {baseline[:8]} → copia actual · {args.repeats} repeticiones por versión")
    for field, label in (("characters", "Caracteres"), ("documents", "Bloques documentales"),
                         ("calls", "Lecturas o invocaciones"), ("repeated", "Caracteres de líneas repetidas")):
        a, b = [sum(getattr(row, field) for row in version.values()) for version in (before, after)]
        print(f"{label}: {a} → {b}")
    print(f"Mediana de tiempo local: {before_seconds:.3f} s → {after_seconds:.3f} s")
    if args.details:
        print("\nRecorrido | Caracteres base → actual | Bloques | Lecturas o llamadas | Repetición")
        print("--- | --- | --- | --- | ---")
        for name, a in before.items():
            b = after[name]
            columns = [f"{getattr(a, field)} → {getattr(b, field)}"
                       for field in ("characters", "documents", "calls", "repeated")]
            print(" | ".join([name, *columns]))
        print("\nLos bloques cuentan archivos, listados, candidatos o vistas previas ofrecidos al lector. "
              "La repetición mide líneas idénticas entre pasos de un mismo recorrido. "
              "El tiempo excluye la preparación de datos y no representa tokens ni consumo de contexto.")


if __name__ == "__main__":
    main()
