#!/usr/bin/env python3
"""Validación de los archivos locales o de una instantánea del índice Git."""

import argparse
import os
import posixpath
import re
import sys
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import quote, unquote

sys.dont_write_bytecode = True

from records import (
    KBError, ROOT, check_secrets, context_eligible, git, is_document, is_index, parse_config,
    parse_document, read_yaml, safe_parts, safe_path, secret_kinds,
)


def local_only(path):
    parts = PurePosixPath(path).parts
    return any(part in (
        ".pending", ".obsidian", ".venv", "venv", ".aws", "__pycache__", ".pytest_cache",
    ) for part in parts) or any(
        part == "config.local.yaml" or part == ".env" or part.startswith(".env.")
        or part.endswith((".tmp", ".swp", ".pyc", ".pyo", "~")) or part == ".DS_Store"
        for part in parts
    )


def working_paths(root, *prefixes):
    result = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *prefixes)
    return sorted({os.fsdecode(name) for name in result.stdout.split(b"\0") if name})


def require_shared_path(root, path):
    safe_parts(path)
    ignored = git(root, "check-ignore", "--no-index", "--quiet", "--", path, check=False)
    if ignored.returncode not in (0, 1):
        raise KBError("No se pudo comprobar si Git ignora el destino.")
    if local_only(path) or ignored.returncode == 0:
        raise KBError("El destino debe poder compartirse por Git.")


def decode_file(path, data):
    if b"\0" not in data:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            pass
    if path.lower().endswith((".md", ".yaml", ".yml")):
        raise KBError("El archivo debe ser texto UTF-8.")
    return None


def take_snapshot(root, staged=False):
    files, errors = {}, []
    if not staged:
        for path in working_paths(root):
            try:
                safe_parts(path)
                if local_only(path):
                    errors.append(f"{path}: archivo exclusivamente local.")
                    continue
                actual = safe_path(root, path)
                if actual.is_file():
                    files[path] = decode_file(path, actual.read_bytes())
            except KBError as error:
                errors.append(f"{path!r}: {error}")
        return files, errors

    entries = {}
    listing = git(root, "ls-files", "--stage", "-z").stdout
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        description, raw_path = entry.split(b"\t", 1)
        mode, oid, stage = description.split()
        path = os.fsdecode(raw_path)
        try:
            safe_parts(path)
        except KBError as error:
            errors.append(f"{path!r}: {error}")
            continue
        if stage != b"0":
            errors.append(f"{path}: conflicto Git sin resolver.")
        elif local_only(path):
            errors.append(f"{path}: archivo exclusivamente local.")
        elif mode not in (b"100644", b"100755"):
            errors.append(f"{path}: el índice contiene un enlace simbólico, submódulo u otro tipo no admitido.")
        else:
            entries[path] = oid

    if entries:
        payload = b"".join(oid + b"\n" for oid in entries.values())
        stream = BytesIO(git(root, "cat-file", "--batch", input_data=payload).stdout)
        empty_paths = set()
        for path, oid in entries.items():
            header = stream.readline().split()
            if len(header) != 3 or header[:2] != [oid, b"blob"]:
                raise KBError("No se pudo leer un archivo del índice de Git.")
            data = stream.read(int(header[2]))
            if stream.read(1) != b"\n":
                raise KBError("La lectura del índice de Git está incompleta.")
            if not data:
                empty_paths.add(path)
            try:
                files[path] = decode_file(path, data)
            except KBError as error:
                errors.append(f"{path}: {error}")
        if empty_paths:
            # Git representa add -N con un blob vacío, pero lo omite en el commit.
            diff = ("diff", "--cached", "--no-renames", "--name-only", "--diff-filter=A", "-z")
            visible = git(root, *diff, "--ita-visible-in-index").stdout.split(b"\0")
            invisible = git(root, *diff, "--ita-invisible-in-index").stdout.split(b"\0")
            for name in set(visible) - set(invisible):
                path = os.fsdecode(name)
                if path in empty_paths:
                    del files[path]
    return files, errors


def collect_documents(files, config):
    documents, errors = [], []
    for path, content in sorted(files.items()):
        if is_document(path) and content is not None:
            try:
                check_secrets(content)
                documents.append(parse_document(path, content, config))
            except KBError as error:
                errors.append(f"{path}: {error}")
    return documents, errors


def escape_markdown(text):
    return re.sub(r"([\\\[\]<>*_" + chr(96) + r"|])", r"\\\1", text)


INDEX_MARKER = "<!-- Generado con scripts/knowledge.py index. -->"


def index_page(title, rows):
    return "\n".join([f"# {title}", "", INDEX_MARKER, "", *rows]) + "\n"


def index_link(source, destination, title):
    relative = posixpath.relpath(destination, posixpath.dirname(source) or ".")
    return f"[{escape_markdown(title)}]({quote(relative)})"


def render_indexes(config, documents):
    projects = config["projects"]
    eligible = [
        doc for doc in sorted(documents, key=lambda item: item.id)
        if context_eligible(doc) and all(projects[owner]["enabled"] for owner in doc.metadata["projects"])
    ]
    indexes, root_rows = {}, []
    for project, data in sorted(projects.items()):
        if not data["enabled"]:
            continue
        entries = [doc for doc in eligible if project in doc.metadata["projects"]]
        project_index = f"projects/{project}/INDEX.md"
        topics = [f"knowledge/{project}/{topic}/" for topic in data.get("index_topics", [])]
        topics = sorted(
            (topic for topic in topics if any(doc.path.startswith(topic) for doc in entries)),
            key=lambda topic: (-topic.count("/"), topic),
        )
        groups = {path: [] for path in [project_index, *(topic + "INDEX.md" for topic in topics)]}
        for doc in entries:
            page = next((topic + "INDEX.md" for topic in topics if doc.path.startswith(topic)), project_index)
            tags = ", ".join(escape_markdown(tag) for tag in doc.metadata.get("tags", []))
            label = index_link(page, doc.path, doc.metadata["title"])
            groups[page].append(f"- {chr(96)}{doc.id}{chr(96)} · {label}" + (f" · {tags}" if tags else ""))
        for topic in topics:
            page = topic + "INDEX.md"
            title = topic.removesuffix("/").rsplit("/", 1)[-1]
            indexes[page] = index_page(escape_markdown(title), groups[page])
            parent = next((other + "INDEX.md" for other in topics if topic != other and topic.startswith(other)), project_index)
            groups[parent].append(f"- {index_link(parent, page, title)}")
        name = data["name"]
        indexes[project_index] = index_page(
            escape_markdown(name), groups[project_index] or ["Todavía no hay conocimiento vigente."],
        )
        root_rows.append(f"- {index_link('INDEX.md', project_index, name)} · {chr(96)}{project}{chr(96)}")
    indexes["INDEX.md"] = index_page("Índice de conocimiento", root_rows or ["No hay proyectos habilitados."])
    return indexes


def index_updates(files, expected):
    changes = {path: text for path, text in expected.items() if files.get(path) != text}
    for path in sorted(files):
        if is_index(path) and path not in expected:
            changes[path] = None
    return changes


def checked_index_updates(root, files, expected):
    changes = index_updates(files, expected)
    for path in changes:
        require_shared_path(root, path)
        original = files.get(path)
        check_secrets(original or "")
        if path != "INDEX.md" and original is not None and INDEX_MARKER not in original.splitlines():
            raise KBError(f"{path}: conserva o mueve el contenido manual antes de regenerar los índices.")
    return changes


MARKDOWN_LINK = re.compile(
    r"(?<!\\)\]\(\s*(?:<([^>\n]+)>|((?:\\.|[^\s()\\]|\([^()\n]*\))+))"
    r"""(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^)\n]*\)))?\s*\)"""
)
REFERENCE_LINK = re.compile(r"(?m)^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*(?:<([^>\n]+)>|(\S+))")
FENCE = re.compile(r"^[ \t]{0,3}(" + chr(96) + r"{3,}|~{3,})(.*)$")
INLINE_CODE = re.compile("(" + chr(96) + "+).*?\\1")


def markdown_targets(content):
    lines = []
    fence = None
    for line in content.splitlines():
        match = FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
        elif match:
            fence = match[1]
        elif not line.startswith(("    ", "\t")):
            lines.append(INLINE_CODE.sub("", line))
    text = re.sub(r"<!--.*?-->", "", "\n".join(lines), flags=re.S)
    for pattern in (MARKDOWN_LINK, REFERENCE_LINK):
        for match in pattern.finditer(text):
            yield re.sub(r"\\([\\()\[\]])", r"\1", match[1] or match[2])


def check_links(path, content, paths):
    errors = []
    for target in markdown_targets(content):
        if target.startswith("//") or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            continue
        destination = unquote(target.split("#", 1)[0].split("?", 1)[0])
        if not destination:
            continue
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), destination))
        if (
            "\\" in destination or destination.startswith("/")
            or resolved == ".." or resolved.startswith("../")
            or (resolved != "." and resolved not in paths)
        ):
            errors.append(f"{path}: enlace relativo inválido o sin destino ({target}).")
    return errors


def validate_snapshot(files, errors=(), check_index=True):
    errors = list(errors)
    try:
        config = parse_config(files.get("config.yaml"))
    except KBError as error:
        return [*errors, f"config.yaml: {error}"]
    documents, document_errors = collect_documents(files, config)
    errors.extend(document_errors)
    documents_by_path = {doc.path: doc for doc in documents}
    declared_ids, paths_by_id = set(), {}
    for doc in documents:
        if doc.id in declared_ids:
            errors.append(f"{doc.path}: identificador duplicado {doc.id} (también en {paths_by_id[doc.id]}).")
        declared_ids.add(doc.id)
        paths_by_id.setdefault(doc.id, doc.path)
    for doc in documents:
        references = list(doc.metadata.get("related", []))
        references.extend(
            source["reference"] for source in doc.metadata.get("sources", [])
            if source["type"] == "document"
        )
        for reference in references:
            if reference == doc.id or reference not in declared_ids:
                errors.append(f"{doc.path}: referencia interna inválida ({reference}).")

    paths = set(files)
    for path in files:
        paths.update(str(parent) for parent in PurePosixPath(path).parents)
    for path, content in sorted(files.items()):
        if path.startswith("knowledge/") and not is_document(path):
            parts = PurePosixPath(path).parts
            if len(parts) < 3 or parts[1] not in config["projects"]:
                errors.append(f"{path}: guarda el archivo en knowledge/PROJECT_ID/ con un proyecto registrado.")
        if content is None:
            continue
        kinds = secret_kinds(content)
        if kinds and not is_document(path):
            errors.append(f"{path}: posibles secretos detectados ({', '.join(kinds)}).")
            continue
        if path.lower().endswith(".md"):
            if is_document(path):
                if path not in documents_by_path:
                    continue
                body = documents_by_path[path].body
            else:
                body = content
            errors.extend(check_links(path, body, paths))
        elif path.lower().endswith((".yaml", ".yml")) and path != "config.yaml":
            try:
                read_yaml(content)
            except KBError as error:
                errors.append(f"{path}: {error}")

    if check_index:
        for path, content in index_updates(files, render_indexes(config, documents)).items():
            state = "huérfano" if content is None else ("obsoleto" if path in files else "faltante")
            errors.append(f"{path}: índice {state}. Ejecuta 'index' y revisa qué archivos están en staging.")
    return errors


def run_validation(root=ROOT, staged=False):
    files, errors = take_snapshot(root, staged)
    errors = validate_snapshot(files, errors)
    if errors:
        for error in errors:
            print(f"Error: {error}", file=sys.stderr)
        return 1
    print("Validación correcta del índice de Git." if staged else "Validación local correcta.")
    return 0


class SpanishParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **{**kwargs, "add_help": False})
        self._positionals.title = "Argumentos"
        self._optionals.title = "Opciones"
        self.add_argument("-h", "--help", action="help", help="muestra esta ayuda y termina")

    def format_help(self):
        return super().format_help().replace("usage:", "Uso:", 1)

    def format_usage(self):
        return super().format_usage().replace("usage:", "Uso:", 1)

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, "Error: argumentos inválidos o incompletos. Consulta --help.\n")


def main():
    parser = SpanishParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="valida la instantánea del índice de Git")
    args = parser.parse_args()
    try:
        return run_validation(staged=args.staged)
    except KBError as error:
        print(f"Error: {error}", file=sys.stderr)
    except (OSError, ValueError):
        print("Error: no se pudo leer la instantánea local o ejecutar Git.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
