"""Registro de proyectos, acceso a archivos y metadatos de KnowledgeBase."""

import datetime as dt
import os
import re
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

try:
    import yaml
except ImportError:
    raise SystemExit("Falta PyYAML. Ejecuta scripts/setup.sh y usa .venv/bin/python.") from None


ROOT = Path(__file__).resolve().parents[1]
PROJECT_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
RECORD_ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
FILE_STEM = re.compile(r"[a-zA-Z0-9]+(?:[._ -][a-zA-Z0-9]+)*")
PROJECT_TYPES = {
    "CONTEXT.md": "context",
    "ARCHITECTURE.md": "architecture",
    "STATUS.md": "status",
    "ROADMAP.md": "roadmap",
    "CONVENTIONS.md": "conventions",
    "TODO.md": "todo",
}
STATUSES = ("draft", "active", "deprecated", "archived")
VERIFICATIONS = ("unverified", "confirmed", "disputed")
DECISIONS = ("proposed", "accepted", "rejected", "superseded")
EVIDENCE_TYPES = ("repository", "documentation", "user", "test", "document", "issue", "release")
SECRET_PATTERNS = {
    "bloque de clave privada": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    "identificador de clave AWS": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "token GitHub": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "clave de API": re.compile(r"\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{35}|xox[baprs]-[A-Za-z0-9-]{15,})\b"),
    "asignación de credencial": re.compile(
        r"""(?im)\b(?:password|passwd|secret|(?:api|access|private)[_-]?key|"""
        r"""(?:access|auth|api)[_-]?token)['"]?\s*[:=]\s*['"]?[A-Za-z0-9./+_=!@#$%&*-]{8,}"""
        r"""(?=['"]?\s*(?:[,;#}\]]|$))"""
    ),
    "credencial en URL": re.compile(r"(?i)\bhttps?://[^\s/@:]+:[^\s/@]+@"),
}


class KBError(Exception):
    pass


class UniqueLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("Alias")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(node.value) != len(mapping):
            raise yaml.YAMLError("Clave duplicada")
        return mapping


def read_yaml(text):
    try:
        return yaml.load(text, Loader=UniqueLoader)
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        mark = getattr(error, "problem_mark", None)
        location = f" en la línea {mark.line + 1}" if mark else ""
        raise KBError(f"YAML inválido{location} o con claves duplicadas o alias.") from None


def dump_yaml(data):
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def secret_kinds(content):
    return [label for label, pattern in SECRET_PATTERNS.items() if pattern.search(content)]


def check_secrets(content):
    kinds = secret_kinds(content)
    if kinds:
        raise KBError("Posibles secretos detectados (" + ", ".join(kinds) + ").")


def valid_string(value):
    return isinstance(value, str) and bool(value.strip())


def valid_label(value):
    return valid_string(value) and all(ch.isprintable() for ch in value)


def valid_date(value):
    if type(value) is dt.date:
        return True
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            dt.date.fromisoformat(value)
        except ValueError:
            return False
        return True
    return False


def safe_parts(relative):
    if not isinstance(relative, str) or "\\" in relative:
        raise KBError("Ruta no válida dentro de KnowledgeBase.")
    path = PurePosixPath(relative)
    if (
        path.is_absolute() or not path.parts or path.as_posix() != relative
        or any(part in (".", "..") or part.casefold() == ".git" for part in path.parts)
        or any(ord(char) < 32 or ord(char) == 127 for char in relative)
    ):
        raise KBError("Ruta no válida dentro de KnowledgeBase.")
    return path.parts


def safe_path(root, relative):
    path = root
    for part in safe_parts(relative):
        path /= part
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise KBError(f"Enlace simbólico no permitido en {relative}.")
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise KBError(f"Tipo de archivo no permitido en {relative}.")
    return path


def read_text(root, relative):
    path = safe_path(root, relative)
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            return stream.read()
    except FileNotFoundError:
        return None
    except UnicodeError:
        raise KBError(f"{relative} debe estar en UTF-8.") from None


def write_text(root, relative, content, expected=None):
    path = safe_path(root, relative)
    if read_text(root, relative) != expected:
        raise KBError(f"{relative} ha cambiado. Revisa los cambios antes de repetir la operación.")
    if content is None:
        if expected is not None:
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        safe_path(root, relative)
        if expected is None:
            try:
                os.link(temporary, path)
            except FileExistsError:
                raise KBError(f"{relative} ya existe.") from None
        else:
            if read_text(root, relative) != expected:
                raise KBError(f"{relative} ha cambiado. Revisa los cambios antes de repetir la operación.")
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def git(root, *args, check=True, input_data=None):
    result = subprocess.run(
        ["git", "-C", os.fspath(root), *args],
        input=input_data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    if check and result.returncode:
        raise KBError(f"Falló la operación local de Git ({args[0]}).")
    return result


def normalize_repository(value):
    invalid = "Repositorio no válido. Usa propietario/repositorio o un remoto SSH o HTTPS sin credenciales."
    if not valid_label(value) or any(char.isspace() for char in value):
        raise KBError(invalid)
    if "://" in value:
        try:
            url = urlsplit(value)
            if (
                url.scheme not in ("https", "http", "ssh") or not url.hostname
                or url.password is not None or (url.scheme != "ssh" and url.username is not None)
                or url.query or url.fragment
            ):
                raise ValueError
            host, path = url.hostname, url.path.removeprefix("/")
            default_port = {"https": 443, "http": 80, "ssh": 22}[url.scheme]
            if host == "ssh.github.com" and url.scheme == "ssh" and url.port == 443:
                host = "github.com"
            elif url.port not in (None, default_port):
                raise ValueError
        except ValueError:
            raise KBError(invalid) from None
    elif match := re.fullmatch(r"(?:[\w.-]+@)?([\w.-]+):(.+)", value, re.ASCII):
        host, path = match.groups()
        path = path.removeprefix("/")
    else:
        host, path = "github.com", value
        first, _, tail = path.partition("/")
        if "." in first and "/" in tail:
            host, path = first, tail
    path = path.removesuffix("/").removesuffix(".git")
    parts = path.split("/")
    if (
        not re.fullmatch(r"[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*", host)
        or len(parts) < 2
        or any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part) for part in parts)
    ):
        raise KBError(invalid)
    host = host.lower()
    if host == "github.com":
        if len(parts) != 2:
            raise KBError(invalid)
        return path.lower()
    return f"{host}/{path}" if "." in host else f"ssh://{host}/{path}"


def project_repositories(data):
    if "repository" in data:
        if "repositories" in data:
            raise KBError("Cada proyecto admite como máximo uno de los campos repository y repositories.")
        return [normalize_repository(data["repository"])]
    values = data.get("repositories", [])
    if not isinstance(values, list):
        raise KBError("repositories debe ser una lista de repositorios.")
    repositories = [normalize_repository(value) for value in values]
    if len(repositories) != len(set(repositories)):
        raise KBError("El proyecto tiene repositorios duplicados.")
    return repositories


def parse_config(text):
    if text is None:
        raise KBError("Falta config.yaml.")
    check_secrets(text)
    config = read_yaml(text)
    if not isinstance(config, dict) or type(config.get("version")) is not int or config["version"] != 1:
        raise KBError("config.yaml debe declarar version: 1.")
    scope = config.get("scope")
    if (
        not isinstance(scope, dict) or scope.get("mode") != "authorized-code-projects-only"
        or scope.get("default_allow") is not False
    ):
        raise KBError("El ámbito debe exigir proyectos de código autorizados y excluir por defecto.")
    projects = config.get("projects")
    if not isinstance(projects, dict):
        raise KBError("projects debe ser un mapa de proyectos.")
    for project, data in projects.items():
        if not isinstance(project, str) or not PROJECT_ID.fullmatch(project):
            raise KBError("Hay un identificador de proyecto inválido.")
        if (
            not isinstance(data, dict) or not valid_label(data.get("name"))
            or type(data.get("enabled")) is not bool
        ):
            raise KBError(f"Registro incompleto o inválido para {project}.")
        try:
            project_repositories(data)
        except KBError as error:
            raise KBError(f"Registro inválido para {project}. {error}") from None
        topics = data.get("index_topics", [])
        if not isinstance(topics, list) or any(
            not isinstance(topic, str) or not topic
            or any(not FILE_STEM.fullmatch(part) for part in topic.split("/"))
            for topic in topics
        ) or len(topics) != len(set(topics)):
            raise KBError(f"index_topics de {project} debe contener rutas temáticas relativas y únicas.")

    settings = {
        "retrieval": {
            "mode": "selective", "max_documents": int, "max_chars": int,
            "reuse_session_context": bool, "automatic_full_context": bool,
            "automatic_refresh": bool, "allow_explicit_override": bool,
            "include_unverified": bool, "include_pending": bool,
        },
        "acquisition": {
            "mode": "significant_milestones", "automatic_session_summary": bool,
            "additional_llm_calls": bool,
        },
        "publication": {
            "minimum_interval_days": int, "require_authorization": bool, "automatic_commit": bool,
            "automatic_push": bool, "automatic_pull_request": bool,
            "max_open_pull_requests": int, "commits_per_batch": int,
        },
    }
    for section, keys in settings.items():
        values = config.get(section)
        if not isinstance(values, dict):
            raise KBError(f"Falta la sección {section} en config.yaml.")
        for key, rule in keys.items():
            value = values.get(key)
            if isinstance(rule, str):
                valid = value == rule
            elif rule is int:
                minimum = 0 if key == "minimum_interval_days" else 1
                valid = type(value) is int and value >= minimum
            else:
                valid = type(value) is bool
            if not valid:
                raise KBError(f"Valor inválido para {section}.{key}.")
    return config


def require_project(config, project, enabled=True):
    data = config["projects"].get(project)
    if data is None or (enabled and not data["enabled"]):
        raise KBError("El proyecto no está registrado o está deshabilitado.")
    return data


def git_worktree(path):
    result = git(path, "rev-parse", "--show-toplevel", check=False)
    if result.returncode == 0:
        return Path(os.fsdecode(result.stdout.removesuffix(b"\n"))).resolve()
    return None


def resolve_project(root, config, path):
    if not path.is_dir():
        raise KBError("La ruta del proyecto debe ser un directorio.")
    worktree = git_worktree(path)
    if worktree is None:
        raise KBError("La ruta no pertenece a un directorio de trabajo Git.")
    return resolve_worktree(root, config, worktree)


def resolve_worktree(root, config, worktree, requested=None):
    remote_urls = git(worktree, "config", "--null", "--get-regexp", r"^remote\..*\.(url|pushurl)$", check=False)
    if remote_urls.returncode not in (0, 1):
        raise KBError("No se pudieron leer los remotos del proyecto.")
    remotes = set()
    unidentified = False
    for entry in remote_urls.stdout.split(b"\0"):
        if not entry:
            continue
        _, _, url = entry.partition(b"\n")
        try:
            remotes.add(normalize_repository(os.fsdecode(url)))
        except KBError:
            unidentified = True
    candidates = []
    if remotes:
        associations = {project: set(project_repositories(data)) for project, data in config["projects"].items()}
        candidates = [project for project, repositories in associations.items() if remotes <= repositories]
        partial_match = any(remotes & repositories for repositories in associations.values())
        if requested is None and partial_match and (len(candidates) != 1 or unidentified):
            raise KBError("Los remotos o sus asociaciones son ambiguos. Indica --project si un registro autorizado cubre todos los remotos.")
    if not remote_urls.stdout:
        local_text = read_text(root, "config.local.yaml")
        if local_text is not None:
            local = read_yaml(local_text)
            if not isinstance(local, dict) or not isinstance(local.get("paths", {}), dict):
                raise KBError("config.local.yaml debe contener un mapa paths.")
            for project, location in local.get("paths", {}).items():
                if project not in config["projects"] or not valid_label(location):
                    raise KBError("Asociación inválida en config.local.yaml.")
                local_path = Path(location).expanduser()
                if not local_path.is_absolute():
                    raise KBError("Las asociaciones de config.local.yaml requieren rutas absolutas.")
                if local_path.resolve() == worktree:
                    candidates.append(project)
    if requested is not None:
        if unidentified or requested not in candidates:
            raise KBError("El proyecto indicado no está autorizado para este repositorio.")
        require_project(config, requested)
        return requested
    if len(candidates) != 1:
        raise KBError("No se ha podido identificar exactamente un proyecto registrado.")
    require_project(config, candidates[0])
    return candidates[0]


def current_project(root, config, requested=None, *, required=False, global_scope=False):
    """Use a registered checkout scope, or an explicit selection in KnowledgeBase."""
    worktree = git_worktree(Path.cwd())
    if worktree is not None and worktree != root.resolve():
        if global_scope:
            raise KBError("La consulta global solo está disponible fuera de un checkout de proyecto.")
        return resolve_worktree(root, config, worktree, requested)
    if requested is not None:
        require_project(config, requested)
    elif required:
        raise KBError("Indica --project al ejecutar el comando fuera del checkout del proyecto.")
    return requested


def document_type(relative):
    parts = safe_parts(relative)
    if is_index(relative):
        raise KBError("El índice se genera automáticamente.")
    if not relative.endswith(".md"):
        raise KBError("El documento objetivo debe ser Markdown (.md).")
    if parts[0] == "knowledge":
        if (
            len(parts) >= 3 and PROJECT_ID.fullmatch(parts[1])
            and all(FILE_STEM.fullmatch(part) for part in (*parts[2:-1], parts[-1][:-3]))
        ):
            return "knowledge", parts[1]
        raise KBError("Guarda las notas en knowledge/PROJECT_ID/ con un nombre de archivo válido.")
    if parts[0] == "projects" and len(parts) >= 3 and PROJECT_ID.fullmatch(parts[1]):
        if len(parts) == 3 and parts[2] in PROJECT_TYPES:
            return PROJECT_TYPES[parts[2]], parts[1]
        if len(parts) == 4 and parts[2] == "decisions" and FILE_STEM.fullmatch(parts[3][:-3]):
            return "adr", parts[1]
    raise KBError("Ruta de documento no admitida. Usa knowledge/PROJECT_ID/ o la estructura de projects/.")


@dataclass
class Document:
    path: str
    metadata: dict
    body: str
    body_line: int = 1

    @property
    def id(self):
        return self.metadata["id"]


def parse_document(path, text, config):
    kind, owner = document_type(path)
    lines = text.replace("\r\n", "\n").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise KBError("Falta el front matter YAML.")
    end = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
    if end is None:
        raise KBError("Falta el cierre del front matter YAML.")
    data = read_yaml("".join(lines[1:end]))
    required = ("id", "title", "type", "projects", "status", "verification", "updated")
    missing = [key for key in required if not isinstance(data, dict) or key not in data]
    if missing:
        raise KBError("Faltan metadatos obligatorios: " + ", ".join(missing) + ".")
    if not isinstance(data["id"], str) or not RECORD_ID.fullmatch(data["id"]) or data["id"].startswith("pending."):
        raise KBError("Identificador de documento inválido o reservado.")
    if not valid_label(data["title"]) or data["type"] != kind:
        raise KBError(f"Título inválido o tipo distinto de {kind}.")
    projects = data["projects"]
    if (
        not isinstance(projects, list) or not projects
        or any(not isinstance(project, str) or project not in config["projects"] for project in projects)
        or len(set(projects)) != len(projects)
        or (owner is not None and owner not in projects)
    ):
        raise KBError("projects debe incluir proyectos registrados, incluido el propietario de la ruta.")
    if data["status"] not in STATUSES or data["verification"] not in VERIFICATIONS:
        raise KBError("Estado de ciclo de vida o de verificación inválido.")
    for key in ("updated", "created", "last_reviewed"):
        if key in data and not valid_date(data[key]):
            raise KBError(f"Fecha inválida en {key}. Usa AAAA-MM-DD.")
    if "created" in data and str(data["created"]) > str(data["updated"]):
        raise KBError("created debe ser anterior o igual a updated.")
    if "author" in data and not valid_label(data["author"]):
        raise KBError("author debe ser texto de una línea.")
    for key in ("tags", "related"):
        if key in data and (not isinstance(data[key], list) or not all(map(valid_label, data[key]))):
            raise KBError(f"{key} debe ser una lista de textos de una línea.")
    sources = data.get("sources", [])
    if not isinstance(sources, list) or any(
        not isinstance(source, dict) or not valid_label(source.get("type"))
        or not valid_label(source.get("reference")) for source in sources
    ):
        raise KBError("sources debe contener mapas con type y reference.")
    if data["verification"] == "confirmed" and not any(source["type"] in EVIDENCE_TYPES for source in sources):
        raise KBError("El conocimiento confirmado requiere una fuente de apoyo verificable.")
    decision = data.get("decision_status")
    if kind == "adr":
        if decision not in DECISIONS:
            raise KBError("Estado de decisión ADR inválido o ausente.")
        if decision in ("rejected", "superseded") and data["status"] not in ("deprecated", "archived"):
            raise KBError("Un ADR rechazado o sustituido debe estar deprecado o archivado.")
        if decision == "accepted" and data["status"] == "draft":
            raise KBError("Un ADR aceptado debe salir del estado de borrador.")
    elif "decision_status" in data:
        raise KBError("decision_status se reserva para los ADR.")
    start = next((index for index in range(end + 1, len(lines)) if lines[index].strip()), len(lines))
    return Document(path, data, "".join(lines[start:]).rstrip(), start + 1)


def render_document(data, body):
    return f"---\n{dump_yaml(data)}---\n\n{body.strip()}\n"


def is_document(path):
    return path.startswith(("projects/", "knowledge/")) and path.lower().endswith(".md") and not is_index(path)


def is_index(path):
    parts = PurePosixPath(path).parts
    return path == "INDEX.md" or (
        len(parts) >= 3 and parts[-1] == "INDEX.md"
        and (parts[0] == "projects" and len(parts) == 3 or parts[0] == "knowledge" and len(parts) >= 4)
    )


def context_eligible(document, include_unverified=False, include_inactive=False):
    data = document.metadata
    if not include_inactive and data.get("decision_status", "accepted") != "accepted":
        return False
    if not include_inactive and data["status"] != "active":
        if not (include_unverified and data["status"] == "draft"):
            return False
    return data["verification"] == "confirmed" or (include_unverified and data["verification"] == "unverified")
