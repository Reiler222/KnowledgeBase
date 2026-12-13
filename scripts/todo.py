"""Revisión y archivado local de tareas Markdown."""

import datetime as dt
import json
import re
from dataclasses import dataclass

from pending import fingerprint
from paging import apply_budget, detail_page, rows_page
from records import KBError, check_secrets, current_project, parse_document, read_text, render_document, valid_label, write_text
from validate import FENCE, checked_index_updates, collect_documents, render_indexes, require_shared_path, take_snapshot, validate_snapshot


LIST_ITEM = re.compile(r"^([ \t]*)([-+*]|\d{1,9}[.)])([ \t]+)(.*)$")
CHECKBOX = re.compile(r"^\[([ xX])\](?:[ \t]+(.*))?$")
TASK_LIKE = re.compile(r"^[ \t]*(?:>[ \t]*|(?:[-+*]|\d+[.)])[ \t]+)*(?:[-+*]|\d+[.)])?\[[ xX]\](?:[ \t]|$)")
TASK_ID = re.compile(r"^\*\*([a-zA-Z0-9][a-zA-Z0-9._-]*)(?:\*\*|[ \t]+[—–-])")
SUMMARY_LIMIT = 240
EMPTY_TODO = "No hay tareas abiertas."


@dataclass
class Task:
    id: str
    title: str
    start: int
    end: int
    indent: str
    checkbox: int
    closed: bool
    summary: str | None
    evidence: str | None
    fields: tuple[int, ...]
    ambiguous: bool
    code_checkboxes: bool


def task_end(lines, start, indent):
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end].startswith(" " * (indent + 1))):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return end


def scan_lists(lines):
    entries, protected, ambiguous = {}, set(), set()
    containers = []
    fence, code_indent = None, None
    blank = True
    for index, original in enumerate(lines):
        line = original.expandtabs(4)
        if not line.strip():
            blank = True
            continue
        indent = len(line) - len(line.lstrip(" "))
        if fence:
            base, marker = fence
            if indent >= base:
                protected.add(index)
                match = FENCE.match(line[base:])
                if match and match[1][0] == marker[0] and len(match[1]) >= len(marker) and not match[2].strip():
                    fence = None
                blank = False
                continue
            fence = None
        if code_indent is not None and indent >= code_indent:
            protected.add(index)
            blank = False
            continue
        code_indent = None
        while containers and indent < containers[-1]:
            containers.pop()
        base = containers[-1] if containers else 0
        if indent >= base + 4:
            if blank:
                code_indent = base + 4
                protected.add(index)
            elif TASK_LIKE.match(line):
                ambiguous.add(index)
            blank = False
            continue
        if match := FENCE.match(line[base:]):
            protected.add(index)
            fence = (base, match[1])
        elif match := LIST_ITEM.fullmatch(line):
            padding = match.start(4)
            if len(match[3]) > 4:
                if TASK_LIKE.match(line):
                    ambiguous.add(index)
            else:
                containers.append(padding)
                checkbox = CHECKBOX.fullmatch(match[4])
                if checkbox and checkbox[2] and checkbox[2].strip():
                    original_item = LIST_ITEM.fullmatch(original)
                    entries[index] = (indent, padding, original_item.start(4) + 1, checkbox[1], checkbox[2].strip())
                elif TASK_LIKE.match(line):
                    ambiguous.add(index)
        elif TASK_LIKE.match(line):
            ambiguous.add(index)
        blank = False
    return entries, protected, ambiguous


def read_tasks(lines):
    tasks, ids = [], set()
    entries, protected, ambiguous = scan_lists(lines)
    normalized = [line.expandtabs(4) for line in lines]
    code_checkboxes = {index for index in protected if TASK_LIKE.match(normalized[index])}
    for index, (indent, padding, mark, state, text) in entries.items():
        end = task_end(normalized, index, indent)
        explicit = TASK_ID.match(text)
        task_id = explicit[1] if explicit else "tarea-" + fingerprint(text)[:12]
        if task_id.casefold() in ids:
            raise KBError(f"El identificador {task_id} se repite. Asigna IDs distintos a las tareas.")
        ids.add(task_id.casefold())
        fields = {}
        for number in range(index + 1, end):
            line = normalized[number]
            if number in protected or not line.startswith(" " * padding):
                continue
            label, separator, value = line[padding:].partition(":")
            if separator and label in ("Resumen", "Evidencia"):
                if label in fields:
                    raise KBError(f"{task_id} contiene más de un campo {label.lower()}.")
                fields[label] = (number, value.strip())
        tasks.append(Task(
            task_id, task_title(text, explicit), index, end, " " * padding, mark, state != " ",
            fields.get("Resumen", (None, None))[1], fields.get("Evidencia", (None, None))[1],
            tuple(number for number, _ in fields.values()),
            any(index < position < end for position in ambiguous),
            any(index < position < end for position in code_checkboxes),
        ))
    return tasks


def task_title(text, explicit):
    if explicit:
        # Use the bold heading when it includes the title. Otherwise the task
        # text follows the bold ID and the list will shorten it to fit.
        remainder = text[explicit.end(1):]
        if remainder.startswith("**"):
            text = remainder[2:]
        else:
            text = remainder.split("**", 1)[0]
        text = re.sub(r"^\s*(?:[—–-]\s+)?", "", text)
    title = text.replace("**", "").strip()
    return title or "Sin título"


def task_row(task):
    state = "cerrada" if task.closed else "abierta"
    title = task.title
    priority = re.match(r"(Alta|Media|Baja)(?:\s*\([^)]*\))?:\s*", title, re.IGNORECASE)
    if priority:
        state += " · " + priority[1].lower()
        title = title[priority.end():]
    if len(title) > 100:
        title = title[:99].rstrip() + "…"
    return f"{task.id} · {state} · {title}"


def task_detail(lines, task, tasks):
    nested = {line for other in tasks if task.start < other.start < task.end
              for line in range(other.start, other.end)}
    body = "\n".join(lines[line] for line in range(task.start, task.end) if line not in nested)
    return f"[{task.id}]\n{body.rstrip()}"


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


def normalize_empty_marker(lines):
    _, protected, ambiguous = scan_lists(lines)
    open_tasks = any(not task.closed for task in read_tasks(lines)) or bool(ambiguous)
    markers = {index for index, line in enumerate(lines) if line == EMPTY_TODO and index not in protected}
    keep = min(markers) if markers and not open_tasks else None
    body = "\n".join(line for index, line in enumerate(lines) if index not in markers or index == keep)
    if not open_tasks and keep is None:
        body = body.rstrip() + "\n\n" + EMPTY_TODO
    return body


def review_page(block, task_id, offset, max_chars, identified):
    print(detail_page(block, offset, max_chars, "" if identified else task_id), end="")

def review_tasks(lines, tasks, limit, max_chars, offset, identified):
    if not tasks:
        print("No hay tareas cerradas sin resumen.\n"[:max_chars], end="")
        return
    blocks = [f"[{task.id}]\n" + "\n".join(lines[task.start:task.end]) for task in tasks[:limit]]
    if offset is not None or len(blocks[0]) >= max_chars:
        if offset is not None and offset >= len(blocks[0]):
            raise KBError("El desplazamiento queda fuera de esta tarea.")
        review_page(blocks[0], tasks[0].id, offset or 0, max_chars, identified)
        return
    full = "\n\n".join(blocks) + "\n"
    if len(tasks) <= limit and len(full) <= max_chars:
        print(full, end="")
        return
    notice = "… Quedan tareas por revisar.\n"
    if len(blocks[0]) + len(notice) + 2 > max_chars:
        notice = "…\n"
    visible = []
    length = len(notice)
    for block in blocks:
        if length + len(block) + 2 > max_chars:
            break
        visible.append(block)
        length += len(block) + 2
    if visible:
        print("\n\n".join(visible) + "\n\n" + notice, end="")
    else:
        review_page(blocks[0], tasks[0].id, 0, max_chars, identified)


def save_task_summary(root, doc, raw, lines, task, args):
    closing = args.action == "close"
    if not closing and not task.closed:
        raise KBError("Solo se pueden resumir tareas cerradas.")
    summary = args.summary.strip()
    evidence = args.evidence.strip() if args.evidence is not None else task.evidence
    if not valid_summary(summary) or (evidence is not None and not valid_label(evidence)):
        raise KBError("Indica un resumen de una línea de hasta 240 caracteres y una evidencia válida si procede.")
    lines = [line for number, line in enumerate(lines) if number not in task.fields]
    fields = [task.indent + "Resumen: " + summary]
    if evidence:
        fields.append(task.indent + "Evidencia: " + evidence)
    if closing and not task.closed:
        line = lines[task.start]
        lines[task.start] = line[:task.checkbox] + "x" + line[task.checkbox + 1:]
    lines[task.start + 1:task.start + 1] = fields
    data = {**doc.metadata, "updated": dt.date.today().isoformat()}
    content = render_document(data, normalize_empty_marker(lines))
    check_secrets(content)
    write_text(root, doc.path, content, raw)
    action = "Tarea cerrada y resumen guardado" if closing and not task.closed else "Resumen guardado"
    print(f"{action} · {task.id}.")


def archive_tasks(root, config, config_raw, doc, raw, lines, tasks, selected, args):
    blocked = [task for task in selected if task.closed and (task.ambiguous or task.code_checkboxes)]
    if args.id and blocked:
        raise KBError(f"{blocked[0].id} contiene casillas que requieren revisión manual. La tarea se conserva.")
    eligible = [
        task for task in selected
        if task.closed and valid_summary(task.summary)
        and (task.evidence is None or valid_label(task.evidence))
        and not task.ambiguous and not task.code_checkboxes
        and not any(task.start < other.start < task.end for other in tasks)
    ]
    if args.id and len(eligible) != len(selected):
        raise KBError("Cada tarea seleccionada debe estar cerrada, tener un resumen válido y tener sus subtareas ya archivadas.")
    if not eligible:
        if blocked:
            print("Se conservan tareas con casillas que requieren revisión manual.")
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
    remaining = normalize_empty_marker([line for number, line in enumerate(lines) if number not in removed])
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
    if blocked:
        preview = "Se conservan tareas con casillas que requieren revisión manual.\n" + preview
    if args.dry_run or args.approve is None:
        if len(preview) > args.max_chars:
            raise KBError("La vista previa supera el presupuesto. Selecciona menos tareas.")
        print(preview, end="")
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
    ids = ", ".join(task.id for task in batch)
    print(f"Tareas archivadas ({len(batch)}): {ids}.\n{path}")


def todo_command(root, config, config_raw, args):
    args.project = current_project(root, config, args.project, required=True)
    path = f"projects/{args.project}/TODO.md"
    raw = read_text(root, path)
    if raw is None:
        raise KBError("El proyecto aún no tiene TODO.md.")
    check_secrets(raw)
    doc = parse_document(path, raw, config)
    lines = doc.body.splitlines()
    tasks = read_tasks(lines)
    selected = select_tasks(tasks, args.id)
    if args.action in ("close", "summarize"):
        task = selected[0]
        if args.action == "close" and (
            task.ambiguous or any(task.start < other.start < task.end and not other.closed for other in tasks)
        ):
            raise KBError(f"{task.id} contiene subtareas abiertas o casillas que requieren revisión manual.")
        save_task_summary(root, doc, raw, lines, task, args)
        return
    apply_budget(config, args)
    if args.action == "list":
        filtered = [task_row(task) for task in selected if args.status == "all"
                    or task.closed == (args.status == "closed")]
        if not filtered and not args.offset:
            print("No hay tareas con ese estado.\n"[:args.max_chars], end="")
        else:
            print(rows_page(filtered, args.offset, args.limit, args.max_chars), end="")
        return
    if args.action == "show":
        print(detail_page(task_detail(lines, selected[0], tasks), args.offset, args.max_chars), end="")
        return
    if args.action == "review":
        identified = bool(args.id and len(args.id) == 1)
        if args.offset is not None and (not identified or args.offset < 0):
            raise KBError("Usa --offset con un solo --id y un desplazamiento de cero o más caracteres.")
        review_tasks(lines, [task for task in selected if task.closed and not valid_summary(task.summary)],
                     args.limit, args.max_chars, args.offset, identified)
    else:
        archive_tasks(root, config, config_raw, doc, raw, lines, tasks, selected, args)
