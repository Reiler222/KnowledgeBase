#!/usr/bin/env python3
"""Consulta y mantenimiento local de KnowledgeBase."""

import argparse
import datetime as dt
import os
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from string import Template

sys.dont_write_bytecode = True

import pending
from records import (
    KBError, PROJECT_ID, PROJECT_TYPES, ROOT, VERIFICATIONS, Document, check_secrets,
    context_eligible, dump_yaml, git, normalize_repository, parse_config, parse_document,
    project_repositories, read_text, require_project, resolve_project, safe_path, valid_label, write_text, yaml,
)
from validate import (
    SpanishParser, collect_documents, render_index, require_shared_path, run_validation, working_paths,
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
        if path.lower().endswith(".md"):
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
    expected = render_index(config, documents)
    original = read_text(root, "INDEX.md")
    if original == expected:
        print("INDEX.md está actualizado.")
    elif check:
        raise KBError("INDEX.md está desactualizado. Ejecuta 'index' para regenerarlo.")
    else:
        write_text(root, "INDEX.md", expected, original)
        print("INDEX.md regenerado.")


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


def document_header(doc, limit=None):
    data = doc.metadata
    header = f"[{doc.id}] {data['title']}\n{doc.path} · {data['status']} · {data['verification']}"
    if "updated" in data:
        header += f" · {data['updated']}"
    if data.get("decision_status"):
        header += f" · {data['decision_status']}"
    if data.get("tags"):
        header += "\nEtiquetas: " + ", ".join(data["tags"])
    if data.get("sources"):
        evidence = "Fuentes: " + " | ".join(
            f"{source['type']} · {source['reference']}" for source in data["sources"]
        )
        room = len(evidence) if limit is None else limit - len(header) - 1
        if len(evidence) <= room:
            header += "\n" + evidence
        elif room > len("Fuentes: ") + 1:
            header += "\n" + evidence[:room - 1].rstrip() + "…"
    return header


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


def bounded_results(documents, max_documents, max_chars, terms):
    if not documents:
        return "Sin resultados disponibles.\n"[:max_chars]
    full = [
        document_header(doc) + ("\n\n" + doc.body if doc.body else "")
        for doc in documents[:max_documents]
    ]
    joined = "\n\n".join(full) + "\n"
    if len(documents) <= max_documents and len(joined) <= max_chars:
        return joined
    notice = "… Se omitió contenido por los límites de recuperación."
    if max_chars < len(notice) * 2:
        notice = "…"
    budget = max_chars - len(notice) - 1
    included = []
    for doc, block in zip(documents, full):
        if len(block) + 2 <= budget:
            included.append(block)
            budget -= len(block) + 2
        elif not included:
            header = document_header(doc, limit=budget - 2)
            if len(header) + 2 <= budget:
                room = budget - len(header) - 4
                snippet = excerpt(doc.body, terms, room) if room > 0 and doc.body else ""
                included.append(header + ("\n\n" + snippet if snippet else ""))
                break
        else:
            break
    return "\n\n".join([*included, notice]) + ("\n" if max_chars > len(notice) else "")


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
    project = args.project
    if project is None:
        # Un show ejecutado desde otro repositorio hereda el ámbito de ese proyecto.
        top = git(Path.cwd(), "rev-parse", "--show-toplevel", check=False)
        if top.returncode == 0 and Path(os.fsdecode(top.stdout.removesuffix(b"\n"))).resolve() != root:
            project = resolve_project(root, config, Path.cwd())
    if project is not None:
        require_project(config, project)
    projects = config["projects"]
    include_pending = options["include_pending"]
    include_unverified = options["include_unverified"]
    documents, _ = repository_documents(root, config)
    selected = [
        doc for doc in documents if context_eligible(doc, include_unverified, include_inactive)
        and all(projects[owner]["enabled"] for owner in doc.metadata["projects"])
        and (project is None or project in doc.metadata["projects"])
    ]
    if include_pending:
        for item, _ in pending.select_candidates(root, config, None):
            if project is not None and item["project"] != project:
                continue
            data = {
                "id": f"pending.{item['id']}", "title": item.get("title", f"Propuesta para {item['target']}"),
                "type": "pending", "projects": [item["project"]], "status": "pendiente",
                "verification": "sin consolidar", "updated": item["date"], "sources": [item["source"]],
            }
            selected.append(Document(pending.candidate_path(item["id"]), data, item["proposal"]))
    if args.command == "show":
        selected = [doc for doc in selected if doc.id == args.document]
        if not selected:
            raise KBError("El documento no está disponible en el ámbito de recuperación.")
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
    print(bounded_results(selected, options["max_documents"], options["max_chars"], terms), end="")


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
    for action, description in {
        "show": "consulta un proyecto", "enable": "habilita un proyecto",
        "disable": "deshabilita un proyecto", "new": "crea las fichas iniciales disponibles",
    }.items():
        project.add_parser(action, help=description).add_argument("project", metavar="PROJECT_ID")
    resolve = project.add_parser("resolve", help="identifica un proyecto por los remotos del directorio Git")
    resolve.add_argument("--path", default=".", metavar="PROJECT_PATH", help="ruta dentro del directorio Git")

    search = commands.add_parser("search", help="busca conocimiento por texto")
    search.add_argument("query", metavar="QUERY")
    context = commands.add_parser("context", help="recupera documentos prioritarios de un proyecto")
    show = commands.add_parser("show", help="recupera un documento por su identificador")
    show.add_argument("document", metavar="DOCUMENT_ID")
    show.add_argument("--include-inactive", action="store_true", help="incluye documentos históricos y ADR sin aceptar")
    for command in (search, context, show):
        command.add_argument("--project", required=command is not show, metavar="PROJECT_ID")
        command.add_argument("--max-documents", type=positive_int, metavar="N", help="límite autorizado de documentos")
        command.add_argument("--max-chars", type=positive_int, metavar="N", help="límite autorizado de caracteres")
        command.add_argument("--include-unverified", action="store_true", default=None, help="incluye borradores y registros sin verificar")
        command.add_argument("--include-pending", action="store_true", default=None, help="incluye candidatos locales")

    index = commands.add_parser("index", help="regenera el índice documental")
    index.add_argument("--check", action="store_true", help="comprueba el índice sin escribir")
    validate = commands.add_parser("validate", help="valida el repositorio")
    validate.add_argument("--staged", action="store_true", help="valida la instantánea del índice de Git")
    commands.add_parser("doctor", help="revisa la configuración y el hook local")

    pending_commands = subcommands(commands.add_parser("pending", help="gestiona candidatos locales"), "action")
    add = pending_commands.add_parser("add", help="guarda una propuesta dentro del ámbito autorizado")
    add.add_argument("--id", required=True, metavar="ID", help="identificador del candidato")
    add.add_argument("--project", required=True, metavar="PROJECT_ID")
    add.add_argument("--target", required=True, metavar="PATH", help="ruta relativa del documento objetivo")
    add.add_argument("--title", metavar="TITLE", help="título de un documento nuevo")
    add.add_argument("--section", metavar="HEADING", help="sustituye el contenido de un encabezado como «## Objetivos»")
    content = add.add_mutually_exclusive_group(required=True)
    content.add_argument("--text", metavar="MARKDOWN", help="contenido técnico propuesto")
    content.add_argument("--stdin", action="store_true", help="lee la propuesta Markdown desde la entrada estándar")
    add.add_argument("--source", required=True, metavar="REFERENCE", help="referencia de apoyo")
    add.add_argument("--source-type", default="repository", metavar="TYPE", help="tipo de fuente, repository por defecto")
    add.add_argument("--reason", required=True, metavar="REASON", help="motivo para conservar la propuesta")
    add.add_argument("--verification", choices=VERIFICATIONS, default="unverified", help="estado de verificación")
    add.add_argument("--replace", action="store_true", help="actualiza el candidato con el mismo identificador")
    for action, description in {
        "list": "lista los candidatos", "review": "muestra los candidatos completos",
        "consolidate": "prepara o aplica un lote autorizado",
    }.items():
        sub = pending_commands.add_parser(action, help=description)
        sub.add_argument("--id", action="append", metavar="ID", help="selecciona un candidato, opción repetible")
        if action == "consolidate":
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument("--dry-run", action="store_true", help="muestra los cambios sin escribir")
            mode.add_argument("--approve", metavar="HASH", help="autoriza la huella de un lote revisado")
    for action, description in {
        "published": "retira candidatos verificados en una referencia publicada",
        "discard": "descarta candidatos seleccionados",
    }.items():
        sub = pending_commands.add_parser(action, help=description)
        sub.add_argument("--id", action="append", required=True, metavar="ID", help="selecciona un candidato, opción repetible")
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
            retrieve(root, config, args)
        elif args.command == "index":
            index_command(root, config, args.check)
        elif args.command == "doctor":
            doctor(root)
        elif args.action == "add":
            pending.add_candidate(root, config, args)
        elif args.action == "consolidate":
            pending.consolidate(root, config, raw, args)
        elif args.action in ("published", "discard"):
            pending.remove_candidates(root, config, args)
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
