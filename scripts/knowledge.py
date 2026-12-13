#!/usr/bin/env python3
"""Consulta y mantenimiento local de KnowledgeBase."""

import argparse
import datetime as dt
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import replace
from pathlib import Path
from string import Template

sys.dont_write_bytecode = True

import pending
from todo import todo_command
from records import (
    KBError, PROJECT_ID, PROJECT_TYPES, ROOT, VERIFICATIONS, Document, check_secrets,
    context_eligible, current_project, dump_yaml, git, normalize_repository, parse_config, parse_document,
    is_document, is_index, project_repositories, read_text, read_yaml, render_document,
    require_project, resolve_project, safe_path, valid_label, write_text, yaml,
)
from validate import (
    SpanishParser, checked_index_updates, collect_documents, index_updates, render_indexes,
    require_shared_path, run_validation, take_snapshot, validate_snapshot, working_paths,
)


def project_command(root, config, raw, args):
    projects = config["projects"]
    action = args.action
    if action == "list":
        for identifier, data in sorted(projects.items()):
            status = "habilitado" if data["enabled"] else "deshabilitado"
            repositories = ", ".join(project_repositories(data)) or "Sin repositorios asociados"
            print(f"{identifier} · {data['name']} · {status} · {repositories}")
        if not projects:
            print("No hay proyectos registrados.")
        return
    if action == "resolve":
        print(resolve_project(root, config, Path(args.path).expanduser()))
        return
    identifier = args.project
    if not PROJECT_ID.fullmatch(identifier):
        raise KBError("El identificador de proyecto debe usar minúsculas, dígitos y guiones.")
    if action == "delete":
        delete_project(root, config, raw, identifier, args.approve)
        return
    if action == "register":
        if identifier in projects:
            raise KBError("Ya existe un proyecto con ese identificador.")
        name = args.name if args.name is not None else identifier
        if not valid_label(name):
            raise KBError("El nombre debe ser un texto de una línea.")
        repositories = list(dict.fromkeys(normalize_repository(value) for value in args.repo))
        projects[identifier] = {"name": name, "repositories": repositories, "enabled": True}
    else:
        data = require_project(config, identifier, enabled=(action == "new"))
        if action == "show":
            status = "habilitado" if data["enabled"] else "deshabilitado"
            print(f"{identifier} · {data['name']} · {status}")
            repositories = project_repositories(data)
            if repositories:
                label = "Repositorio" if len(repositories) == 1 else "Repositorios"
                print(f"{label}: {', '.join(repositories)}")
            else:
                print("Sin repositorios asociados.")
            return
        if action == "new":
            create_project_files(root, config, identifier)
            return
        if action == "add-repo":
            repositories = project_repositories(data)
            updated_repositories = list(dict.fromkeys([*repositories, *map(normalize_repository, args.repo)]))
            if updated_repositories == repositories:
                print("Los repositorios indicados ya están asociados al proyecto.")
                return
            data.pop("repository", None)
            data["repositories"] = updated_repositories
        else:
            data["enabled"] = action == "enable"
    updated = dump_yaml(config)
    parse_config(updated)
    if updated != raw:
        write_text(root, "config.yaml", updated, raw)
    print(f"Registro actualizado para {identifier}. Ejecuta 'index' para actualizar INDEX.md.")


def delete_project(root, config, raw, project, approval):
    require_project(config, project, enabled=False)
    files, errors = take_snapshot(root)
    documents, parsing_errors = collect_documents(files, config)
    errors.extend(parsing_errors)
    docs = {doc.path: doc for doc in documents}
    changes = {}
    for path, content in files.items():
        owned = path.startswith((f"projects/{project}/", f"knowledge/{project}/"))
        doc = docs.get(path)
        if owned and not is_index(path):
            if not doc or doc.metadata["projects"] != [project]:
                errors.append(f"{path}: mueve el archivo compartido o adjunto antes de retirar el proyecto.")
            else:
                changes[path] = (content, None)
        elif doc and project in doc.metadata["projects"]:
            metadata = dict(doc.metadata)
            metadata["projects"] = [owner for owner in metadata["projects"] if owner != project]
            changes[path] = (content, render_document(metadata, doc.body))
    for item, original in pending.candidates(root, config).values():
        if item["project"] == project:
            changes[pending.candidate_path(item["id"])] = (original, None)
        elif item["target"] in changes:
            errors.append(f"Revisa o descarta el candidato {item['id']} de otro proyecto antes de continuar.")

    local_path = "config.local.yaml"
    local_raw = read_text(root, local_path)
    if local_raw is not None:
        local = read_yaml(local_raw)
        if not isinstance(local, dict) or not isinstance(local.get("paths", {}), dict):
            raise KBError("config.local.yaml debe contener un mapa paths.")
        if project in local.get("paths", {}):
            del local["paths"][project]
            changes[local_path] = (local_raw, dump_yaml(local))

    new_config = {**config, "projects": {key: data for key, data in config["projects"].items() if key != project}}
    new_raw = dump_yaml(new_config)
    updated = files.copy()
    for path, (_, content) in changes.items():
        if path in updated:
            if content is None:
                del updated[path]
            else:
                updated[path] = content
    updated["config.yaml"] = new_raw
    if not errors:
        documents, parsing_errors = collect_documents(updated, new_config)
        errors.extend(parsing_errors)
        for path, content in checked_index_updates(root, updated, render_indexes(new_config, documents)).items():
            changes[path] = (updated.get(path), content)
            if content is None:
                del updated[path]
            else:
                updated[path] = content
        errors.extend(validate_snapshot(updated))
    changes["config.yaml"] = (raw, new_raw)

    print(f"Retirada del proyecto {project}")
    for path, (before, after) in changes.items():
        action = "Retirar" if after is None else ("Crear" if before is None else "Actualizar")
        print(f"- {action} {path}")
    if errors:
        raise KBError("Resuelve estos bloqueos antes de retirar el proyecto:\n" + "\n".join(errors))
    payload = [(path, pending.fingerprint(before), pending.fingerprint(after))
               for path, (before, after) in sorted(changes.items())]
    fingerprint = pending.fingerprint(json.dumps([project, payload]))
    print(f"Huella del borrado: {fingerprint}")
    if approval is None:
        print("Revisa el alcance y repite el comando con --approve y esta huella para aplicarlo.")
        return
    if approval != fingerprint:
        raise KBError("La huella de borrado no coincide. Revisa de nuevo el alcance.")
    if any(read_text(root, path) != before for path, (before, _) in changes.items()):
        raise KBError("El alcance ha cambiado. Prepara otra vista previa.")
    applied = []
    try:
        for path, (before, after) in changes.items():
            write_text(root, path, after, before)
            applied.append(path)
    except (OSError, KBError):
        restore_errors = []
        for path in reversed(applied):
            before, after = changes[path]
            try:
                write_text(root, path, before, after)
            except (OSError, KBError):
                restore_errors.append(path)
        if restore_errors:
            raise KBError("Revisa los archivos que no se pudieron restaurar: " + ", ".join(restore_errors)) from None
        raise
    print(f"Proyecto {project} retirado de KnowledgeBase.")


def create_project_files(root, config, project):
    changes = {}
    for filename in PROJECT_TYPES:
        path = f"projects/{project}/{filename}"
        if read_text(root, path) is not None:
            continue
        require_shared_path(root, path)
        template = read_text(root, f"templates/{filename}")
        if template is None:
            raise KBError(f"Falta la plantilla {filename}.")
        try:
            content = Template(template).substitute(project=project, date=dt.date.today().isoformat())
        except (KeyError, ValueError):
            raise KBError(f"Variables de plantilla inválidas en {filename}.") from None
        check_secrets(content)
        parse_document(path, content, config)
        changes[path] = content
    for path, content in changes.items():
        write_text(root, path, content)
        print(f"Creado {path}.")
    if not changes:
        print("El proyecto ya tiene todas las fichas.")


def repository_documents(root, config):
    files, errors = {}, []
    for path in working_paths(root, "projects/", "knowledge/"):
        if is_document(path):
            try:
                content = read_text(root, path)
                if content is not None:
                    files[path] = content
            except (KBError, OSError):
                errors.append(f"{path!r}: no se puede leer como documento local seguro.")
    documents, parsing_errors = collect_documents(files, config)
    ids = Counter(doc.id for doc in documents)
    for identifier, count in sorted(ids.items()):
        if count > 1:
            errors.append(f"Identificador duplicado: {identifier}.")
    return [doc for doc in documents if ids[doc.id] == 1], [*errors, *parsing_errors]


def index_command(root, config, check):
    documents, errors = repository_documents(root, config)
    if errors:
        raise KBError("\n".join(errors))
    files = {}
    for path in working_paths(root, "INDEX.md", "projects/", "knowledge/"):
        if is_index(path) and (original := read_text(root, path)) is not None:
            files[path] = original
    expected = render_indexes(config, documents)
    if check:
        if changes := index_updates(files, expected):
            raise KBError("Índices faltantes, obsoletos o huérfanos: " + ", ".join(changes))
    else:
        for path, content in checked_index_updates(root, files, expected).items():
            write_text(root, path, content, files.get(path))
    print("Índices actualizados.")


def normalized(text):
    return "".join(char for char in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(char))


def relevance(document, terms):
    data = document.metadata
    fields = [
        (normalized(document.id), 8), (normalized(data["title"]), 6),
        (normalized(" ".join(data.get("tags", []))), 4), (normalized(document.body), 1),
    ]
    scores = [sum(weight for field, weight in fields if term in field) for term in terms]
    return sum(scores) if all(scores) else 0


def document_header(doc, limit=None, terms=()):
    data = doc.metadata
    header = f"[{doc.id}] {data['title']}\n{doc.path} · {data['status']} · {data['verification']}"
    if "updated" in data:
        header += f" · {data['updated']}"
    if data.get("decision_status"):
        header += f" · {data['decision_status']}"
    if data.get("tags"):
        header += "\nEtiquetas: " + ", ".join(data["tags"])
    sources = [f"{source['type']} · {source['reference']}" for source in data.get("sources", [])]
    evidence = "Fuentes: " + " | ".join(sources) if sources else ""
    full = header + ("\n" + evidence if evidence else "")
    if limit is None or len(full) <= limit:
        return full
    label = f"[{doc.id}] {data['status']}/{data['verification']}"
    if data.get("decision_status"):
        label += f" · {data['decision_status']}"
    if len(label) >= limit:
        return label[:max(0, limit - 1)] + "…" if limit else ""
    room = limit - len(label) - 1
    if sources and room > len("Fuentes: ") + 1:
        sources.sort(key=lambda source: -sum(term in normalized(source) for term in terms))
        evidence = "Fuentes: " + " | ".join(sources)
        label += "\n" + (evidence if len(evidence) <= room else evidence[:room - 1].rstrip() + "…")
    return label


def excerpt(body, terms, available):
    if not terms:
        return body[:available].rstrip()
    offset = 0
    for line in body.splitlines(keepends=True):
        searchable = normalized(line)
        matches = [(position, term) for term in terms if (position := searchable.find(term)) != -1]
        if matches:
            position, term = min(matches)
            hit = offset + position
            if hit + len(term) <= available:
                return body[:available].rstrip()
            start = max(0, hit - available // 4)
            boundary = body.rfind("\n", start, hit)
            if boundary != -1:
                start = boundary + 1
            return ("… " + body[start:start + max(0, available - 2)]).rstrip()[:available]
        offset += len(line)
    return body[:available].rstrip()


def bounded_results(documents, max_documents, max_chars, terms, errors=False, empty="Sin resultados disponibles."):
    warning = "Se omitieron documentos con errores o IDs duplicados." if errors else ""
    if warning and max_chars < len(warning) * 2:
        warning = "⚠ Documentos omitidos." if max_chars >= 44 else "⚠"
    if not documents:
        return ("\n".join(filter(None, (warning, empty))) + "\n")[:max_chars]
    full = [
        document_header(doc) + ("\n\n" + doc.body if doc.body else "")
        for doc in documents[:max_documents]
    ]
    joined = "\n\n".join([*full, *([warning] if warning else [])]) + "\n"
    if len(documents) <= max_documents and len(joined) <= max_chars:
        return joined
    notice = "… Se omitió contenido por los límites de recuperación."
    if max_chars < len(notice) * 2:
        notice = "…"
    footer = "\n".join(filter(None, (notice, warning)))
    if len(footer) >= max_chars:
        return (warning or notice)[:max_chars]
    budget = max_chars - len(footer) - 1
    included = []
    for doc, block in zip(documents, full):
        if len(block) + 2 <= budget:
            included.append(block)
            budget -= len(block) + 2
        elif not included:
            available = budget - 2
            if available >= 8:
                reserve = min(len(doc.body), max(1, available // 3))
                header_limit = available - reserve - (2 if reserve else 0)
                header = document_header(doc, limit=header_limit, terms=terms)
                room = available - len(header) - 2
                snippet = excerpt(doc.body, terms, room) if room > 0 and doc.body else ""
                included.append(header + ("\n\n" + snippet if snippet else ""))
                break
        else:
            break
    return "\n\n".join([*included, footer]) + "\n"


def heading_label(heading):
    return heading.split(" ", 1)[1]


def select_section(doc, section=None):
    lines = doc.body.splitlines()
    headings = list(pending.markdown_headings(lines))
    if section is None:
        if not headings:
            return replace(doc, body="El documento no tiene encabezados Markdown.")
        rows = ["Encabezados y líneas del archivo:"]
        for start, depth, title in headings:
            end = next((index for index, level, _ in headings if index > start and level <= depth), len(lines))
            while end > start + 1 and not lines[end - 1].strip():
                end -= 1
            first, last = doc.body_line + start, doc.body_line + end - 1
            rows.append(f"L{first}–L{last} · {title}")
        return replace(doc, body="\n".join(rows))
    key = section.strip()
    if not key:
        raise KBError("Indica un encabezado para --section.")
    line_selector = re.fullmatch(r"L([1-9][0-9]*)", key)
    if line_selector:
        wanted = int(line_selector[1])
        matches = [(index, depth, title) for index, depth, title in headings if doc.body_line + index == wanted]
    else:
        matches = [(index, depth, title) for index, depth, title in headings
                   if normalized(key) == normalized(title if key.startswith("#") else heading_label(title))]
    if not matches:
        raise KBError("No se encontró la sección. Usa --headings para ver sus títulos y líneas.")
    if len(matches) > 1:
        raise KBError("El nombre de la sección es ambiguo. Usa --headings y su línea (por ejemplo, --section L24).")
    start, depth, title = matches[0]
    end = next((index for index, level, _ in headings if index > start and level <= depth), len(lines))
    return replace(doc, body="\n".join([title, *lines[start + 1:end]]).rstrip())


def search_excerpt(doc, terms, width=420):
    # Prefer the line containing the most distinct search terms. The document
    # header still carries the ID, path and evidence, even for metadata matches.
    lines = doc.body.splitlines(keepends=True)
    best = None
    offset = 0
    for line in lines:
        text = normalized(line)
        hits = [position for term in terms if (position := text.find(term)) != -1]
        if hits and (best is None or len(hits) > best[0]):
            best = len(hits), offset + min(hits)
        offset += len(line)
    text = doc.body
    start = max(0, best[1] - width // 4) if best is not None else 0
    # Start on a line boundary when it does not skip the match.
    if start and (boundary := text.find("\n", start, best[1])) != -1:
        start = boundary + 1
    end = min(len(text), start + width)
    snippet = ("… " if start else "") + text[start:end].strip() + (" …" if end < len(text) else "")
    if not snippet:
        snippet = "Coincidencia en los metadatos."
    return replace(doc, body="Extracto · " + snippet)


def retrieve(root, config, args):
    settings = config["retrieval"]
    overrides = ("max_documents", "max_chars", "include_unverified", "include_pending")
    options = {
        key: settings[key] if getattr(args, key, None) is None else getattr(args, key)
        for key in overrides
    }
    include_inactive = getattr(args, "include_inactive", False)
    if not settings["allow_explicit_override"] and (
        include_inactive or any(options[key] > settings[key] for key in overrides)
    ):
        raise KBError("La configuración no permite ampliaciones explícitas de recuperación.")
    project = current_project(root, config, args.project, required=args.command != "show")
    projects = config["projects"]
    include_pending = options["include_pending"]
    include_unverified = options["include_unverified"]
    documents, errors = repository_documents(root, config)
    selected = [
        doc for doc in documents if context_eligible(doc, include_unverified, include_inactive)
        and all(projects[owner]["enabled"] for owner in doc.metadata["projects"])
        and (project is None or project in doc.metadata["projects"])
    ]
    if include_pending:
        for item, _ in pending.select_candidates(root, config, None, project):
            data = {
                "id": f"pending.{item['id']}", "title": item.get("title", f"Propuesta para {item['target']}"),
                "type": "pending", "projects": [item["project"]], "status": "pendiente",
                "verification": "sin consolidar", "updated": item["date"], "sources": [item["source"]],
            }
            selected.append(Document(pending.candidate_path(item["id"]), data, item["proposal"]))
    if args.command == "show":
        selected = [doc for doc in selected if doc.id == args.document]
        if not selected:
            message = bounded_results([], 0, options["max_chars"], (), bool(errors),
                                      "El documento no está disponible en el ámbito de recuperación.")
            print(message, end="", file=sys.stderr)
            return 1
        if project is None and len(selected[0].metadata["projects"]) != 1:
            raise KBError("El documento se comparte entre varios proyectos. Indica --project.")

    terms = re.findall(r"\w+", normalized(args.query)) if args.command == "search" else []
    if args.command == "search" and not terms:
        raise KBError("La búsqueda requiere al menos una palabra.")
    scores = {doc.id: relevance(doc, terms) for doc in selected} if terms else {}
    if terms:
        selected = [doc for doc in selected if scores[doc.id]]
    kinds = ("context", "architecture", "status", "conventions", "roadmap", "adr", "knowledge", "todo", "pending")
    lifecycle = {"active": 0, "draft": 1, "deprecated": 2, "archived": 3, "pendiente": 4}
    selected.sort(key=lambda doc: (
        doc.metadata["verification"] != "confirmed", lifecycle[doc.metadata["status"]],
        -scores.get(doc.id, 0), kinds.index(doc.metadata["type"]), doc.id,
    ))
    if args.command == "show" and (args.headings or args.section is not None):
        selected = [select_section(selected[0], args.section)]
    if args.command == "search" and args.excerpt:
        selected = [search_excerpt(doc, terms) for doc in selected[:options["max_documents"] + 1]]
    print(bounded_results(selected, options["max_documents"], options["max_chars"], terms, bool(errors)), end="")
    return 0


def doctor(root):
    print(f"Repositorio: {root}")
    print(f"Python: {sys.version.split()[0]} · PyYAML: {yaml.__version__}")
    hooks = git(root, "config", "--get", "core.hooksPath", check=False)
    active = hooks.returncode == 0 and hooks.stdout.rstrip() == b".githooks"
    executable = os.access(safe_path(root, ".githooks/pre-commit"), os.X_OK)
    status = "activo y ejecutable" if active and executable else "sin activar o con otra configuración"
    print(f"Hook local: {status}.")
    ignored = git(root, "check-ignore", "--quiet", "--", ".pending/candidato.yaml", check=False)
    if ignored.returncode != 0:
        raise KBError(".pending no está ignorado por Git.")
    print("Configuración válida. Git ignora .pending/.")


def positive_int(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("se requiere un entero positivo")
    return result


def subcommands(parser, dest):
    return parser.add_subparsers(dest=dest, required=True, title="Comandos", metavar="COMANDO")


def build_parser():
    parser = SpanishParser(description=__doc__)
    commands = subcommands(parser, "command")
    project = subcommands(commands.add_parser("project", help="gestiona el registro autorizado"), "action")
    project.add_parser("list", help="lista los proyectos registrados")
    register = project.add_parser("register", help="registra un proyecto autorizado")
    register.add_argument("project", metavar="PROJECT_ID")
    register.add_argument("--repo", action="append", default=[], metavar="REPOSITORY", help="remoto Git asociado, opción repetible")
    register.add_argument("--name", metavar="NAME", help="nombre visible del proyecto")
    add_repo = project.add_parser("add-repo", help="asocia repositorios a un proyecto registrado")
    add_repo.add_argument("project", metavar="PROJECT_ID")
    add_repo.add_argument("--repo", action="append", required=True, metavar="REPOSITORY", help="remoto Git asociado, opción repetible")
    delete = project.add_parser("delete", help="revisa o aplica la retirada de un proyecto")
    delete.add_argument("project", metavar="PROJECT_ID")
    delete.add_argument("--approve", metavar="HASH", help="autoriza la huella de la retirada revisada")
    for action, description in {
        "show": "consulta un proyecto", "enable": "habilita un proyecto",
        "disable": "deshabilita un proyecto", "new": "crea las fichas iniciales disponibles",
    }.items():
        project.add_parser(action, help=description).add_argument("project", metavar="PROJECT_ID")
    resolve = project.add_parser("resolve", help="identifica un proyecto por los remotos del directorio Git")
    resolve.add_argument("--path", default=".", metavar="PROJECT_PATH", help="ruta dentro del directorio Git")

    search = commands.add_parser("search", help="busca conocimiento por texto")
    search.add_argument("query", metavar="QUERY")
    search.add_argument("--excerpt", action="store_true", help="muestra un extracto relevante por resultado")
    context = commands.add_parser("context", help="recupera documentos prioritarios de un proyecto")
    show = commands.add_parser("show", help="recupera un documento por su identificador")
    show.add_argument("document", metavar="DOCUMENT_ID")
    show_mode = show.add_mutually_exclusive_group()
    show_mode.add_argument("--headings", action="store_true", help="lista encabezados y sus rangos de líneas")
    show_mode.add_argument("--section", metavar="HEADING", help="limita la lectura a un encabezado y sus subsecciones")
    show.add_argument("--include-inactive", action="store_true", help="incluye documentos históricos y ADR sin aceptar")
    for command in (search, context, show):
        command.add_argument("--project", metavar="PROJECT_ID", help="proyecto habilitado; se infiere en su checkout")
        command.add_argument("--max-documents", type=positive_int, metavar="N", help="límite autorizado de documentos")
        command.add_argument("--max-chars", type=positive_int, metavar="N", help="límite autorizado de caracteres")
        command.add_argument("--include-unverified", action="store_true", default=None, help="incluye borradores y registros sin verificar")
        command.add_argument("--include-pending", action="store_true", default=None, help="incluye candidatos locales")

    index = commands.add_parser("index", help="regenera el índice documental")
    index.add_argument("--check", action="store_true", help="comprueba el índice sin escribir")
    validate = commands.add_parser("validate", help="valida el repositorio")
    validate.add_argument("--staged", action="store_true", help="valida la instantánea del índice de Git")
    commands.add_parser("doctor", help="revisa la configuración y el hook local")

    todo = subcommands(commands.add_parser("todo", help="consulta, cierra y archiva tareas"), "action")
    task_list = todo.add_parser("list", help="lista IDs, títulos breves y estados de tareas")
    task_show = todo.add_parser("show", help="muestra una sola tarea por ID")
    task_list.add_argument("--status", choices=("open", "closed", "all"), default="open")
    task_list.add_argument("--offset", type=int, default=0, metavar="N", help="continúa la lista desde esta posición")
    task_show.add_argument("--offset", type=int, default=0, metavar="N", help="continúa la tarea desde este carácter")
    review = todo.add_parser("review", help="muestra tareas cerradas que aún necesitan un resumen")
    summarize = todo.add_parser("summarize", help="asocia un resumen a una tarea cerrada")
    close = todo.add_parser("close", help="cierra una tarea y guarda su resumen y evidencia")
    archive = todo.add_parser("archive", help="prepara o archiva un lote de tareas resumidas")
    for command in (task_list, task_show, review, summarize, close, archive):
        command.add_argument("--project", metavar="PROJECT_ID", help="proyecto habilitado; se infiere en su checkout")
    for command in (task_list, review, archive):
        command.add_argument("--id", action="append", metavar="ID", help="selecciona tareas por ID")
        command.add_argument("--limit", type=positive_int, metavar="N", help="tamaño del lote")
        command.add_argument("--max-chars", type=positive_int, metavar="N", help="presupuesto de salida")
    review.add_argument("--offset", type=int, metavar="N", help="continúa la lectura de una tarea en este carácter")
    task_show.add_argument("--max-chars", type=positive_int, metavar="N", help="presupuesto de salida")
    task_show.set_defaults(limit=None)
    task_show.add_argument("--id", required=True, nargs=1, metavar="ID")
    for command in (summarize, close):
        command.add_argument("--id", required=True, nargs=1, metavar="ID")
        command.add_argument("--summary", required=True, metavar="TEXT", help="resultado breve de la tarea")
        command.add_argument("--evidence", metavar="REFERENCE", help="referencia de apoyo")
    mode = archive.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="muestra el lote sin escribir")
    mode.add_argument("--approve", metavar="HASH", help="autoriza archivar un lote revisado")

    pending_commands = subcommands(commands.add_parser("pending", help="gestiona candidatos locales"), "action")
    add = pending_commands.add_parser("add", help="guarda una propuesta dentro del ámbito autorizado")
    add.add_argument("--id", required=True, metavar="ID", help="identificador del candidato")
    add.add_argument("--project", metavar="PROJECT_ID", help="proyecto habilitado; se infiere en su checkout")
    add.add_argument("--target", required=True, metavar="PATH", help="ruta relativa del documento objetivo")
    add.add_argument("--title", metavar="TITLE", help="título de un documento nuevo")
    add.add_argument("--section", metavar="HEADING", help="sustituye el contenido de un encabezado como «## Objetivos»")
    content = add.add_mutually_exclusive_group(required=True)
    content.add_argument("--text", metavar="MARKDOWN", help="contenido técnico propuesto")
    content.add_argument("--stdin", action="store_true", help="lee la propuesta Markdown desde la entrada estándar")
    content.add_argument("--promote", action="store_true", help="propone confirmar y activar un borrador tras revisar su evidencia completa")
    add.add_argument("--source", required=True, metavar="REFERENCE", help="referencia de apoyo")
    add.add_argument("--source-type", default="repository", metavar="TYPE", help="tipo de fuente, repository por defecto")
    add.add_argument("--reason", required=True, metavar="REASON", help="motivo para conservar la propuesta")
    add.add_argument("--verification", choices=VERIFICATIONS, help="estado de verificación de una aportación")
    add.add_argument("--replace", action="store_true", help="actualiza el candidato con el mismo identificador")
    for action, description in {
        "list": "lista los candidatos", "review": "muestra los candidatos completos",
        "consolidate": "prepara o aplica un lote autorizado",
    }.items():
        sub = pending_commands.add_parser(action, help=description)
        sub.add_argument("--id", action="append", metavar="ID", help="selecciona un candidato, opción repetible")
        if action in ("list", "review"):
            scope = sub.add_mutually_exclusive_group()
            scope.add_argument("--project", metavar="PROJECT_ID", help="limita la consulta a un proyecto habilitado")
            scope.add_argument("--all", action="store_true", help="consulta explícitamente todos los proyectos habilitados")
            sub.add_argument("--limit", type=positive_int, metavar="N", help="máximo de candidatos")
            sub.add_argument("--max-chars", type=positive_int, metavar="N", help="presupuesto de salida")
            sub.add_argument("--offset", type=int, default=0, metavar="N",
                             help="continúa la lista, o un candidato en caracteres con review --id")
        if action == "consolidate":
            sub.add_argument("--project", metavar="PROJECT_ID", help="limita el lote a un proyecto habilitado")
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument("--dry-run", action="store_true", help="muestra los cambios sin escribir")
            mode.add_argument("--approve", metavar="HASH", help="autoriza la huella de un lote revisado")
    for action, description in {
        "published": "retira candidatos verificados en una referencia publicada",
        "discard": "descarta candidatos seleccionados",
    }.items():
        sub = pending_commands.add_parser(action, help=description)
        sub.add_argument("--id", action="append", required=True, metavar="ID", help="selecciona un candidato, opción repetible")
        sub.add_argument("--project", metavar="PROJECT_ID", help="limita la retirada a un proyecto habilitado")
        sub.add_argument("--confirm", action="store_true", help="confirma la retirada de los IDs seleccionados")
        if action == "published":
            sub.add_argument("--ref", default="origin/main", metavar="REF", help="referencia local de seguimiento remoto")
    return parser


def main(root=ROOT, argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "validate":
            return run_validation(root, staged=args.staged)
        raw = read_text(root, "config.yaml")
        config = parse_config(raw)
        if args.command == "project":
            project_command(root, config, raw, args)
        elif args.command in ("search", "context", "show"):
            return retrieve(root, config, args)
        elif args.command == "index":
            index_command(root, config, args.check)
        elif args.command == "doctor":
            doctor(root)
        elif args.command == "todo":
            todo_command(root, config, raw, args)
        elif args.action == "add":
            pending.add_candidate(root, config, args)
        elif args.action == "consolidate":
            pending.consolidate(root, config, raw, args)
        elif args.action in ("published", "discard"):
            pending.remove_candidates(root, config, raw, args)
        else:
            pending.review_candidates(root, config, args)
        return 0
    except KBError as error:
        print(f"Error: {error}", file=sys.stderr)
    except (OSError, EOFError, ValueError):
        print("Error: no se pudo completar la operación local. Comprueba los permisos, las rutas y Git.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
