"""Revisión y archivado local de tareas Markdown."""

import datetime as dt
import json
import re
from dataclasses import dataclass

from pending import fingerprint
from records import KBError, check_secrets, parse_document, read_text, render_document, require_project, valid_label, write_text
from validate import FENCE, checked_index_updates, collect_documents, render_indexes, require_shared_path, take_snapshot, validate_snapshot


CHECKBOX = re.compile(r"^( *)([-+*]|\d+[.)])[ \t]+\[([ xX])\][ \t]+(.+)$")
TASK_ID = re.compile(r"^\*\*([a-zA-Z0-9][a-zA-Z0-9._-]*)(?:\*\*|[ \t]+[—–-])")
SUMMARY_LIMIT = 240


@dataclass
class Task:
    id: str
    start: int
    end: int
    indent: str
    closed: bool
    summary: str | None
    evidence: str | None
    fields: tuple[int, ...]


def task_end(lines, start, indent):
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end].startswith(" " * (indent + 1))):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return end


def read_tasks(lines):
    tasks, ids, fenced = [], set(), set()
    fence = None
    for index, line in enumerate(lines):
        match = FENCE.match(line.lstrip())
        if fence:
            fenced.add(index)
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
        elif match:
            fenced.add(index)
            fence = match[1]
    for index, line in enumerate(lines):
        if index in fenced or not (match := CHECKBOX.fullmatch(line)):
            continue
        indent = len(match[1])
        parent = next((task for task in reversed(tasks) if task.start < index < task.end), None)
        if indent >= (len(parent.indent) if parent else 0) + 4:
            continue
        end = task_end(lines, index, indent)
        text = match[4].strip()
        explicit = TASK_ID.match(text)
        task_id = explicit[1] if explicit else "tarea-" + fingerprint(text)[:12]
        if task_id.casefold() in ids:
            raise KBError(f"El identificador {task_id} se repite. Asigna IDs distintos a las tareas.")
        ids.add(task_id.casefold())
        padding = " " * (indent + len(match[2]) + 1)
        fields = {}
        for number in range(index + 1, end):
            if number in fenced or not lines[number].startswith(padding):
                continue
            label, separator, value = lines[number][len(padding):].partition(":")
            if separator and label in ("Resumen", "Evidencia"):
                if label in fields:
                    raise KBError(f"{task_id} contiene más de un campo {label.lower()}.")
                fields[label] = (number, value.strip())
        tasks.append(Task(
            task_id, index, end, padding, match[3] != " ",
            fields.get("Resumen", (None, None))[1], fields.get("Evidencia", (None, None))[1],
            tuple(number for number, _ in fields.values()),
        ))
    return tasks


def select_tasks(tasks, ids):
    if not ids:
        return tasks
    requested = {task_id.casefold() for task_id in ids}
    selected = [task for task in tasks if task.id.casefold() in requested]
    if len(selected) != len(requested):
        raise KBError("Algún ID de tarea no existe en el TODO.")
    return selected


def valid_summary(value):
    return valid_label(value) and len(value) <= SUMMARY_LIMIT


def review_tasks(lines, tasks, limit, max_chars):
    if not tasks:
        print("No hay tareas cerradas sin resumen.\n"[:max_chars], end="")
        return
    blocks = [f"[{task.id}]\n" + "\n".join(lines[task.start:task.end]) for task in tasks[:limit]]
    full = "\n\n".join(blocks) + "\n"
    if len(tasks) <= limit and len(full) <= max_chars:
        print(full, end="")
        return
    notice = "… Quedan tareas o fragmentos por revisar." if max_chars >= 80 else "…"
    room = max_chars - len(notice) - 2
    if room > 0:
        print("\n\n".join(blocks)[:room].rstrip() + "\n" + notice + "\n", end="")
    else:
        print(notice, end="")


def summarize_task(root, doc, raw, lines, task, args):
    if not task.closed:
        raise KBError("Solo se pueden resumir tareas cerradas.")
    summary = args.summary.strip()
    evidence = args.evidence.strip() if args.evidence is not None else task.evidence
    if not valid_summary(summary) or (evidence is not None and not valid_label(evidence)):
        raise KBError("Indica un resumen de una línea de hasta 240 caracteres y una evidencia válida si procede.")
    lines = [line for number, line in enumerate(lines) if number not in task.fields]
    fields = [task.indent + "Resumen: " + summary]
    if evidence:
        fields.append(task.indent + "Evidencia: " + evidence)
    lines[task.start + 1:task.start + 1] = fields
    data = {**doc.metadata, "updated": dt.date.today().isoformat()}
    content = render_document(data, "\n".join(lines))
    check_secrets(content)
    write_text(root, doc.path, content, raw)
    print(f"Resumen guardado · {task.id}.")


def archive_tasks(root, config, config_raw, doc, raw, lines, tasks, selected, args):
    eligible = [
        task for task in selected
        if task.closed and valid_summary(task.summary)
        and (task.evidence is None or valid_label(task.evidence))
        and not any(task.start < other.start < task.end for other in tasks)
    ]
    if args.id and len(eligible) != len(selected):
        raise KBError("Cada tarea seleccionada debe estar cerrada, tener un resumen válido y tener sus subtareas ya archivadas.")
    if not eligible:
        print("No hay tareas cerradas con resumen válido y listas para archivar.")
        return
    if args.id and len(eligible) > args.limit:
        raise KBError("La selección supera el tamaño del lote. Reduce la selección o revisa --limit.")
    batch = eligible[:args.limit]
    today = dt.date.today().isoformat()
    rows = []
    for task in batch:
        rows.append(f"- **{task.id}** · {task.summary}")
        if task.evidence:
            rows.append(f"  - Evidencia · {task.evidence}")
    contents = "\n".join(rows)
    batch_id = fingerprint(json.dumps([doc.path, fingerprint(raw), today, [task.id for task in batch]]))[:16]
    path = f"knowledge/{args.project}/history/{today}-{batch_id}.md"
    require_shared_path(root, path)
    if read_text(root, path) is not None:
        raise KBError(f"{path} ya existe. Se conserva el historial anterior.")
    data = {
        "id": f"knowledge.{args.project}.history.{today}-{batch_id}", "title": f"Tareas archivadas · {today}",
        "type": "knowledge", "projects": [args.project], "status": "archived",
        "verification": doc.metadata["verification"], "updated": today,
        "sources": [{"type": "document", "reference": doc.id}],
    }
    history = render_document(data, "# Tareas archivadas\n\n" + contents)
    removed = {number for task in batch for number in range(task.start, task.end)}
    remaining = "\n".join(line for number, line in enumerate(lines) if number not in removed)
    if not read_tasks(remaining.splitlines()):
        remaining = remaining.rstrip() + "\n\nNo hay tareas abiertas."
    history_link = f"[Historial de tareas](../../knowledge/{args.project}/history/)"
    if history_link not in remaining:
        remaining = remaining.rstrip() + "\n\n" + history_link
    metadata = {**doc.metadata, "updated": today}
    updated = render_document(metadata, remaining)
    files, errors = take_snapshot(root)
    if files.get(doc.path) != raw or path in files:
        raise KBError("El TODO o el destino cambió. Prepara otra vista previa.")
    prospective = {**files, doc.path: updated, path: history}
    docs, invalid = collect_documents(prospective, config)
    errors.extend(invalid)
    changes = {path: (None, history), doc.path: (raw, updated)}
    for index_path, content in checked_index_updates(root, prospective, render_indexes(config, docs)).items():
        changes[index_path] = (prospective.get(index_path), content)
        if content is None:
            del prospective[index_path]
        else:
            prospective[index_path] = content
    errors.extend(validate_snapshot(prospective))
    if errors:
        raise KBError("\n".join(errors))
    payload = [(name, fingerprint(before), fingerprint(after)) for name, (before, after) in changes.items()]
    digest = fingerprint(json.dumps([fingerprint(config_raw), payload]))
    preview = f"Archivo del lote · {path}\n\n{contents}\n\nHuella del archivado: {digest}\n"
    if len(preview) > args.max_chars:
        raise KBError("La vista previa supera el presupuesto. Selecciona menos tareas.")
    print(preview, end="")
    if args.dry_run or args.approve is None:
        return
    if args.approve != digest:
        raise KBError("La huella del archivado ha cambiado. Prepara otra vista previa.")
    if read_text(root, "config.yaml") != config_raw or any(
        read_text(root, name) != before for name, (before, _) in changes.items()
    ):
        raise KBError("El alcance ha cambiado. Prepara otra vista previa.")
    applied = []
    try:
        for name, (before, after) in changes.items():
            write_text(root, name, after, before)
            applied.append(name)
    except (OSError, KBError):
        restore_errors = []
        for name in reversed(applied):
            before, after = changes[name]
            try:
                write_text(root, name, before, after)
            except (OSError, KBError):
                restore_errors.append(name)
        if restore_errors:
            raise KBError("Revisa los archivos que no se pudieron restaurar: " + ", ".join(restore_errors)) from None
        raise


def todo_command(root, config, config_raw, args):
    require_project(config, args.project)
    path = f"projects/{args.project}/TODO.md"
    raw = read_text(root, path)
    if raw is None:
        raise KBError("El proyecto aún no tiene TODO.md.")
    check_secrets(raw)
    doc = parse_document(path, raw, config)
    lines = doc.body.splitlines()
    tasks = read_tasks(lines)
    selected = select_tasks(tasks, args.id)
    if args.action == "summarize":
        summarize_task(root, doc, raw, lines, selected[0], args)
        return
    settings = config["retrieval"]
    for key, default in (("limit", settings["max_documents"]), ("max_chars", settings["max_chars"])):
        value = getattr(args, key)
        if value is None:
            setattr(args, key, default)
        elif value > default and not settings["allow_explicit_override"]:
            raise KBError("La configuración no permite ampliar el presupuesto.")
    if args.action == "review":
        review_tasks(lines, [task for task in selected if task.closed and not valid_summary(task.summary)],
                     args.limit, args.max_chars)
    else:
        archive_tasks(root, config, config_raw, doc, raw, lines, tasks, selected, args)
