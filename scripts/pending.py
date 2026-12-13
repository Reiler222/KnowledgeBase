"""Candidatos locales y propuestas de consolidación por lotes."""

import datetime as dt
import difflib
import hashlib
import json
import re
import sys
from dataclasses import dataclass

from paging import apply_budget, detail_page, rows_page
from records import (
    EVIDENCE_TYPES, KBError, PROJECT_TYPES, RECORD_ID, VERIFICATIONS, check_secrets,
    current_project, document_type, dump_yaml, git, parse_document, read_text, read_yaml, render_document,
    safe_path, valid_date, valid_label, valid_string, write_text,
)
from validate import FENCE, checked_index_updates, collect_documents, render_indexes, require_shared_path, take_snapshot, validate_snapshot


ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(\S.*)$")


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else None


def candidate_path(candidate_id):
    if not isinstance(candidate_id, str) or not RECORD_ID.fullmatch(candidate_id):
        raise KBError("Identificador de candidato inválido.")
    return f".pending/{candidate_id}.yaml"


def markdown_headings(lines):
    fence = None
    in_comment = False
    for index, line in enumerate(lines):
        match = FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
        elif in_comment or line.lstrip().startswith("<!--"):
            in_comment = "-->" not in line
        elif match:
            fence = match[1]
        elif heading := ATX_HEADING.fullmatch(line):
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading[2]).rstrip()
            yield index, len(heading[1]), f"{heading[1]} {title}"


def section_span(lines, section):
    headings = list(markdown_headings(lines))
    matches = [(index, level) for index, level, title in headings if title == section]
    if len(matches) != 1:
        raise KBError("El encabezado de la sección debe aparecer exactamente una vez en el documento objetivo.")
    start, level = matches[0]
    end = next((index for index, depth, _ in headings if index > start and depth <= level), len(lines))
    return start + 1, end


def parse_candidate(path, raw, config):
    check_secrets(raw)
    item = read_yaml(raw)
    if not isinstance(item, dict) or candidate_path(item.get("id")) != path:
        raise KBError("El identificador del candidato debe coincidir con su nombre de archivo.")
    project = item.get("project")
    if not isinstance(project, str) or project not in config["projects"]:
        raise KBError("El candidato no pertenece a un proyecto registrado.")
    kind, owner = document_type(item.get("target"))
    if project != owner and (kind != "knowledge" or item.get("base") is None):
        raise KBError("El candidato apunta a la carpeta de otro proyecto.")
    source = item.get("source")
    promotion = item.get("promotion", False)
    if (
        not isinstance(source, dict) or not valid_label(source.get("type"))
        or not valid_label(source.get("reference")) or type(promotion) is not bool
        or (item.get("proposal") != "" if promotion else not valid_string(item.get("proposal")))
        or not valid_label(item.get("reason")) or not valid_date(item.get("date"))
        or item.get("verification") not in VERIFICATIONS
        or ("title" in item and not valid_label(item["title"]))
    ):
        raise KBError("Metadatos incompletos o inválidos en un candidato.")
    if item["verification"] == "confirmed" and source["type"] not in EVIDENCE_TYPES:
        raise KBError("El candidato confirmado requiere una fuente de apoyo verificable.")
    base = item.get("base")
    if "base" not in item or (base is not None and (not isinstance(base, str) or not re.fullmatch(r"[a-f0-9]{64}", base))):
        raise KBError("Falta la huella de la versión de origen del candidato.")
    if promotion and (base is None or item["verification"] != "confirmed" or kind == "adr" or "section" in item):
        raise KBError("La promoción requiere evidencia verificada de una ficha o nota existente.")
    if "section" in item:
        section = item["section"]
        heading = ATX_HEADING.fullmatch(section) if valid_label(section) else None
        if not heading or base is None:
            raise KBError("La edición por secciones requiere un documento existente y un encabezado como «## Objetivos».")
        level = len(heading[1])
        if any(depth <= level for _, depth, _ in markdown_headings(item["proposal"].splitlines())):
            raise KBError("El reemplazo solo admite subencabezados de menor jerarquía que la sección elegida.")
    return item


def candidates(root, config, project=None, ids=None):
    directory = safe_path(root, ".pending")
    if not directory.exists():
        return {}
    if not directory.is_dir():
        raise KBError(".pending debe ser un directorio.")
    found = {}
    entries = ([root / candidate_path(candidate_id) for candidate_id in sorted(set(ids))]
               if ids else sorted(directory.glob("*.yaml")))
    for entry in entries:
        path = f".pending/{entry.name}"
        try:
            raw = read_text(root, path)
            if raw is None:
                continue
            if project is not None:
                metadata = read_yaml(raw)
                if isinstance(metadata, dict) and metadata.get("project") != project:
                    continue
            item = parse_candidate(path, raw, config)
        except KBError as error:
            if project is not None:
                raise KBError("Hay un candidato inválido. Revisa los archivos locales de .pending/.") from None
            raise KBError(f"{path}: {error}") from None
        found[item["id"]] = (item, raw)
    return found


def target_document(path, content, config, project):
    if content is None:
        return None
    check_secrets(content)
    doc = parse_document(path, content, config)
    owners = doc.metadata["projects"]
    if project not in owners or not all(config["projects"][owner]["enabled"] for owner in owners):
        raise KBError("El documento objetivo incluye proyectos ajenos o deshabilitados.")
    return doc


def add_candidate(root, config, args):
    args.project = current_project(root, config, args.project, required=True)
    path = candidate_path(args.id)
    kind, owner = document_type(args.target)
    if kind != "knowledge" and args.project != owner:
        raise KBError("El candidato apunta a la carpeta de otro proyecto.")
    require_shared_path(root, args.target)
    base = read_text(root, args.target)
    doc = target_document(args.target, base, config, args.project)
    if base is None:
        if args.project != owner:
            raise KBError("El candidato apunta a la carpeta de otro proyecto.")
        if kind in PROJECT_TYPES.values() or not args.title:
            raise KBError("Para un documento nuevo usa --title, o crea la ficha del proyecto con project new.")
    if args.promote:
        if args.text is not None or args.stdin or args.section is not None or args.title is not None:
            raise KBError("Una promoción revisa el documento completo y se prepara sin texto, título ni sección.")
        if args.verification not in (None, "confirmed"):
            raise KBError("Una promoción requiere el estado de verificación confirmed.")
        if doc is None or doc.metadata["status"] != "draft":
            raise KBError("Solo se pueden promover borradores existentes.")
        if not any(line.strip() and not line.lstrip().startswith(("#", "<!--")) for line in doc.body.splitlines()):
            raise KBError("La promoción requiere un borrador con contenido revisable.")
        proposal = ""
    else:
        if args.text is None and not args.stdin:
            raise KBError("Indica --text o --stdin para preparar una aportación.")
        proposal = (args.text if args.text is not None else sys.stdin.read()).replace("\r\n", "\n").strip()
    item = {
        "id": args.id, "project": args.project, "target": args.target, "proposal": proposal,
        "source": {"type": args.source_type, "reference": args.source}, "reason": args.reason,
        "date": dt.date.today().isoformat(), "verification": args.verification or "unverified", "base": fingerprint(base),
    }
    if args.promote:
        item["promotion"] = True
        item["verification"] = "confirmed"
    if args.title is not None:
        item["title"] = args.title
    if args.section is not None:
        item["section"] = args.section
    raw = dump_yaml(item)
    parse_candidate(path, raw, config)
    if args.section is not None:
        section_span(doc.body.splitlines(), args.section)
    existing = candidates(root, config)
    current = existing.get(args.id)
    if current and current[0]["project"] != args.project:
        raise KBError("El identificador ya pertenece a otro proyecto.")
    proposal_fields = ("project", "target", "proposal", "section", "promotion")
    revision_fields = ("source", "verification", "base", "title", "reason")
    for previous, _ in existing.values():
        if all(previous.get(key) == item.get(key) for key in proposal_fields):
            if all(previous.get(key) == item.get(key) for key in revision_fields):
                print(f"Ya existe un candidato idéntico ({previous['id']}).")
                return
            if previous["id"] != args.id or not args.replace:
                raise KBError(f"La propuesta revisa el candidato {previous['id']}. Usa --id {previous['id']} --replace.")
    if current and not args.replace:
        raise KBError("El identificador ya existe. Usa --replace para actualizar el candidato.")
    write_text(root, path, raw, current[1] if current else None)
    print(f"Candidato guardado en {path}.")


def select_candidates(root, config, ids, project=None):
    existing = candidates(root, config, project, ids)
    enabled = {key: pair for key, pair in existing.items() if config["projects"][pair[0]["project"]]["enabled"]}
    if ids:
        if not set(ids) <= enabled.keys():
            raise KBError("Algún candidato seleccionado no existe o su proyecto está deshabilitado.")
        return [enabled[key] for key in sorted(set(ids))]
    return list(enabled.values())


def pending_summary(item):
    return f"{item['id']} · {item['project']} · {item['target']} · {item['verification']} · {item['date']}"


def review_block(item):
    lines = [pending_summary(item)]
    if "section" in item:
        lines.append(f"  Sección que se va a sustituir · {item['section']}")
    if item.get("promotion"):
        lines.append("  Promoción a activo y confirmado · Revisa la evidencia de todo el documento.")
    source = item["source"]
    lines.extend([f"  Fuente: {source['type']} · {source['reference']}", f"  Motivo: {item['reason']}"])
    if item["proposal"]:
        lines.extend(["", item["proposal"]])
    return "\n".join(lines)


def review_candidates(root, config, args):
    apply_budget(config, args)
    project = current_project(root, config, args.project, global_scope=args.all)
    selected = select_candidates(root, config, args.id, project)
    items = [item for item, _ in selected]
    if not (project or args.all or args.id) and len({item["project"] for item in items}) > 1:
        raise KBError("Hay candidatos de varios proyectos. Indica --project, --id o --all.")
    identified = args.action == "review" and bool(args.id and len(set(args.id)) == 1)
    if identified:
        print(detail_page(review_block(items[0]), args.offset, args.max_chars), end="")
        return
    if not items and not args.offset:
        print("No hay candidatos en el ámbito seleccionado.\n"[:args.max_chars], end="")
        return
    format_item = review_block if args.action == "review" else pending_summary
    print(rows_page([format_item(item) for item in items], args.offset, args.limit, args.max_chars), end="")


@dataclass
class Change:
    path: str
    before: str | None
    after: str | None


def proposal_present(item, doc):
    if item.get("promotion"):
        return doc.metadata["status"] == "active" and doc.metadata["verification"] == "confirmed"
    proposal = item["proposal"].strip()
    if "section" in item:
        lines = doc.body.splitlines()
        start, end = section_span(lines, item["section"])
        return "\n".join(lines[start:end]).strip() == proposal
    return f"\n\n{proposal}\n\n" in f"\n\n{doc.body}\n\n"


def proposal_applied(item, doc):
    return proposal_present(item, doc) and item["source"] in doc.metadata.get("sources", [])


def prepare_change(item, before, config):
    path = item["target"]
    doc = target_document(path, before, config, item["project"])
    proposal = item["proposal"].strip()
    if doc and proposal_applied(item, doc):
        return None
    if fingerprint(before) != item["base"]:
        raise KBError("El documento objetivo ha cambiado desde que se preparó el candidato.")
    if doc:
        data = dict(doc.metadata)
        if data["status"] in ("archived", "deprecated") or data.get("decision_status", "proposed") != "proposed":
            raise KBError("El documento es histórico o el ADR ya se ha resuelto. Prepara un documento nuevo.")
        if data["verification"] == "confirmed" and item["verification"] != "confirmed":
            raise KBError("Una aportación sin confirmar requiere revisión antes de editar un documento confirmado.")
        if data["verification"] != item["verification"] and "disputed" in (
            data["verification"], item["verification"],
        ):
            raise KBError("La aportación y el documento discrepan en su estado de verificación.")
        data["sources"] = list(data.get("sources", []))
        data["updated"] = max(str(data["updated"]), str(item["date"]))
        if item.get("promotion"):
            if data["status"] != "draft":
                raise KBError("Solo se pueden promover borradores existentes.")
            data.update(status="active", verification="confirmed")
            body = doc.body
        elif proposal_present(item, doc):
            body = doc.body
        elif "section" in item:
            lines = doc.body.splitlines()
            start, end = section_span(lines, item["section"])
            body = "\n\n".join(part for part in ("\n".join(lines[:start]), proposal, "\n".join(lines[end:])) if part)
        else:
            body = f"{doc.body}\n\n{proposal}" if doc.body else proposal
    else:
        kind, _ = document_type(path)
        if kind in PROJECT_TYPES.values() or "title" not in item:
            raise KBError("Falta la ficha de proyecto o el título del documento nuevo.")
        slug = re.sub(r"[^a-z0-9]+", "-", path[:-3].lower()).strip("-")
        identifier = f"project.{item['project']}.adr.{slug}" if kind == "adr" else f"knowledge.{slug.removeprefix('knowledge-')}"
        data = {
            "id": identifier, "title": item["title"], "type": kind, "projects": [item["project"]],
            "status": "active" if kind != "adr" and item["verification"] == "confirmed" else "draft",
            "verification": item["verification"], "updated": item["date"], "sources": [],
        }
        if kind == "adr":
            data["decision_status"] = "proposed"
        body = f"# {item['title']}\n\n{proposal}"
    if item["source"] not in data["sources"]:
        data["sources"].append(item["source"])
    return Change(path, before, render_document(data, body))


def consolidation_plan(root, config, selected):
    files, errors = take_snapshot(root)
    changes, messages, by_path = [], [], {}
    for item, _ in selected:
        path = item["target"]
        try:
            require_shared_path(root, path)
            before = read_text(root, path)
            if before is not None and files.get(path) != before:
                raise KBError("El destino no forma parte de la instantánea local.")
            if change := prepare_change(item, before, config):
                if path in by_path:
                    raise KBError(f"Hay dos propuestas para el mismo destino ({by_path[path]} y {item['id']}).")
                by_path[path] = item["id"]
                changes.append(change)
            else:
                messages.append(f"{item['id']}: la propuesta ya está en el documento objetivo.")
        except KBError as error:
            errors.append(f"{item['id']} ({path}): {error}")
    if not errors and (changes or messages):
        updated = {**files, **{change.path: change.after for change in changes}}
        documents, document_errors = collect_documents(updated, config)
        errors.extend(document_errors)
        if not errors:
            try:
                for path, content in checked_index_updates(root, updated, render_indexes(config, documents)).items():
                    changes.append(Change(path, updated.get(path), content))
                    if content is None:
                        del updated[path]
                    else:
                        updated[path] = content
                errors.extend(validate_snapshot(updated))
            except KBError as error:
                errors.append(str(error))
    return changes, errors, messages


def consolidate(root, config, config_raw, args):
    project = current_project(root, config, args.project, required=not args.id)
    selected = select_candidates(root, config, args.id, project)
    changes, errors, messages = consolidation_plan(root, config, selected)
    for message in messages:
        print(message)
    if errors:
        for error in errors:
            print(f"Conflicto: {error}", file=sys.stderr)
        raise KBError("El lote necesita revisión. No se aplicaron cambios.")
    if not changes:
        print("No hay cambios que consolidar.")
        return
    payload = json.dumps([
        fingerprint(config_raw), [fingerprint(raw) for _, raw in selected],
        [(change.path, fingerprint(change.before), fingerprint(change.after)) for change in changes],
    ])
    approval = fingerprint(payload)
    if args.approve is None:
        for change in changes:
            print("".join(difflib.unified_diff(
                (change.before or "").splitlines(keepends=True),
                (change.after or "").splitlines(keepends=True),
                fromfile=change.path if change.before is not None else "(nuevo)",
                tofile=change.path if change.after is not None else "(retirado)",
            )), end="")
        print(f"Huella del lote: {approval}")
    if args.dry_run:
        return
    if args.approve is None and sys.stdin.isatty():
        args.approve = input("Para autorizar el lote mostrado, introduce su huella: ").strip()
    if args.approve != approval:
        raise KBError("El lote requiere autorización mediante la huella de la propuesta revisada (--approve).")
    if (read_text(root, "config.yaml") != config_raw or current_project(root, config, args.project) != project
            or select_candidates(root, config, args.id, project) != selected):
        raise KBError("La configuración, el ámbito o los candidatos han cambiado. Revisa el lote de nuevo.")
    for change in changes:
        if read_text(root, change.path) != change.before:
            raise KBError("Los documentos han cambiado. Revisa el lote de nuevo.")
    for change in changes:
        write_text(root, change.path, change.after, change.before)
    print(f"Lote consolidado en {len(changes)} archivos: " + ", ".join(change.path for change in changes))


def published_commit(root, ref):
    tracking = f"refs/remotes/{ref.removeprefix('refs/remotes/')}"
    if git(root, "check-ref-format", tracking, check=False).returncode:
        raise KBError("Usa una referencia local de seguimiento remoto, como origin/main.")
    result = git(root, "rev-parse", "--verify", "--end-of-options", f"{tracking}^{{commit}}", check=False)
    if result.returncode:
        raise KBError("La referencia de seguimiento remoto no está disponible en este clon.")
    return result.stdout.decode("ascii").strip()


def remove_candidates(root, config, config_raw, args):
    project = current_project(root, config, args.project)
    selected = select_candidates(root, config, args.id, project)
    print("Candidatos seleccionados · " + ", ".join(item["id"] for item, _ in selected))
    if args.action == "published":
        commit = published_commit(root, args.ref)
        for item, _ in selected:
            path = item["target"]
            blob = git(root, "cat-file", "blob", f"{commit}:{path}", check=False)
            doc = None if blob.returncode else target_document(path, blob.stdout.decode("utf-8"), config, item["project"])
            if not doc or not proposal_applied(item, doc):
                raise KBError(f"La referencia {args.ref} no acredita la publicación de {item['id']}.")
    if not args.confirm:
        print("Revisa la selección y usa --confirm para retirar esos candidatos.")
        return
    if (read_text(root, "config.yaml") != config_raw or current_project(root, config, args.project) != project
            or select_candidates(root, config, args.id, project) != selected):
        raise KBError("La configuración, el ámbito o los candidatos han cambiado. Revisa la selección de nuevo.")
    for item, _ in selected:
        safe_path(root, candidate_path(item["id"])).unlink()
    print(f"Candidatos retirados · {len(selected)}.")
