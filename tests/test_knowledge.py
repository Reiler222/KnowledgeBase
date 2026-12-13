"""Pruebas locales con datos y repositorios sintéticos."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from records import KBError, PROJECT_TYPES, dump_yaml, normalize_repository, read_yaml, render_document


class KnowledgeBaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="pruebas-kb-")
        self.addCleanup(temporary.cleanup)
        self.temp = Path(temporary.name)
        self.repo = self.temp / "KnowledgeBase de prueba"
        self.repo.mkdir()
        self.env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Pruebas",
            "GIT_AUTHOR_EMAIL": "pruebas@example.invalid",
            "GIT_COMMITTER_NAME": "Pruebas",
            "GIT_COMMITTER_EMAIL": "pruebas@example.invalid",
            "KNOWLEDGEBASE_PYTHON": sys.executable,
        }
        for path in (".gitignore", "requirements.txt"):
            shutil.copy2(ROOT / path, self.repo / path)
        config = read_yaml((ROOT / "config.yaml").read_text(encoding="utf-8"))
        config["projects"] = {}
        self.write("config.yaml", dump_yaml(config))
        for directory in ("scripts", ".githooks"):
            shutil.copytree(
                ROOT / directory, self.repo / directory, ignore=shutil.ignore_patterns("__pycache__"),
            )
        (self.repo / "templates").mkdir()
        for filename in PROJECT_TYPES:
            shutil.copy2(ROOT / "templates" / filename, self.repo / "templates" / filename)
        self.git("init", "-q")
        self.cli("index")

    def execute(self, *args, cwd=None, ok=True, stdin=None):
        result = subprocess.run(
            args, cwd=cwd or self.repo, env=self.env, input=stdin,
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def cli(self, *args, **kwargs):
        return self.execute(sys.executable, "-B", str(self.repo / "scripts/knowledge.py"), *args, **kwargs)

    def git(self, *args, **kwargs):
        return self.execute("git", *args, **kwargs)

    def write(self, path, text):
        output = self.repo / path
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
        return output

    def register(self, project="demo", repo="example-user/demo"):
        self.cli("project", "register", project, "--repo", repo)

    def document(self, path="knowledge/demo/notas.md", identifier="knowledge.notas", project="demo", **metadata):
        data = {
            "id": identifier, "title": "Cámara isométrica", "type": "knowledge",
            "projects": [project], "updated": "2026-12-11", "status": "active",
            "verification": "confirmed",
            "sources": [{"type": "test", "reference": "Prueba de integración de cámara"}],
            "tags": ["renderizado"],
        }
        body = metadata.pop("body", "Las capas estáticas se agrupan.")
        return self.write(path, render_document({**data, **metadata}, body))

    def add(self, candidate="camara", target="knowledge/demo/camara.md", proposal="Renderizar desde una cámara fija.",
            section=None, source="Prueba de cámara", verification="confirmed", **kwargs):
        args = (
            "--id", candidate, "--project", "demo", "--target", target, "--title", "Cámara fija",
            "--text", proposal, "--source-type", "test", "--source", source,
            "--reason", "Decisión reutilizable", "--verification", verification,
        )
        extra = ("--replace",) if kwargs.pop("replace", False) else ()
        if section is not None:
            extra += ("--section", section)
        return self.cli("pending", "add", *args, *extra, **kwargs)

    def approval(self, *extra):
        result = self.cli("pending", "consolidate", "--project", "demo", "--dry-run", *extra)
        return re.search(r"Huella del lote: ([a-f0-9]{64})", result.stdout)[1], result.stdout

    def stage_valid_repo(self):
        self.cli("index")
        self.git("add", "--all")

    def test_selective_todo_includes_status_and_pages_without_reading_other_tasks(self):
        self.register()
        self.cli("project", "new", "demo")
        path = self.repo / "projects/demo/TODO.md"
        path.write_text(path.read_text() + (
            "\n## Actual\n\n- [ ] **KB-21 — Alta: Reducir salidas.** Detalle largo.\n"
            "  Un párrafo que solo pertenece a la primera tarea.\n"
            "  - [ ] **HIJA** Detalle independiente de la subtarea.\n"
            "- [x] **KB-22** Consultar tareas.\n"
            "- [ ] **KB-23** " + "Texto extenso " * 30 + "\n"
            "\n```md\n- [ ] **FALSA** Ejemplo de código.\n```\n"
        ))
        command = ("todo", "list", "--project", "demo", "--limit", "1")
        first = self.cli(*command).stdout
        self.assertIn("KB-21 · abierta · alta · Reducir salidas", first)
        self.assertNotIn("Detalle largo", first)
        self.assertNotIn("HIJA", first)
        self.assertIn("--offset 1", first)
        self.assertIn("HIJA · abierta", self.cli(*command, "--offset", "1").stdout)
        closed = self.cli("todo", "list", "--project", "demo", "--status", "closed").stdout
        self.assertIn("KB-22 · cerrada", closed)
        self.assertNotIn("KB-21", closed)
        self.assertNotIn("FALSA", self.cli("todo", "list", "--project", "demo", "--status", "all").stdout)
        show = ("todo", "show", "--project", "demo", "--id", "KB-21")
        detail = self.cli(*show).stdout
        self.assertIn("Un párrafo", detail)
        self.assertNotIn("HIJA", detail)
        self.assertNotIn("KB-22", detail)
        page = self.cli(*show, "--max-chars", "60").stdout
        offset = re.search(r"\[\+(\d+)\]", page)[1]
        continuation = self.cli(*show, "--offset", offset).stdout
        self.assertEqual(page.split("\n[+")[0] + continuation, detail)
        self.assertEqual(len(self.cli(*command, "--max-chars", "1").stdout), 1)
        self.cli("todo", "list", "--project", "missing", ok=False)
        self.cli(*show, "--offset", "99999", ok=False)

    def test_section_retrieval_exact_ranges_code_ambiguity_and_excerpts(self):
        self.register()
        body = (
            "# Resumen\n\nTexto general.\n\n```md\n## Oculto\n```\n\n"
            "## Detalle\n\nPrimera sección.\n\n### Subtema\n\nSubsección útil.\n\n"
            "## Detalle\n\nSegunda sección.\n\n## Búsqueda\n\n"
            + "contexto habitual " * 220 + "marca tardía extraordinaria " + "contexto final " * 15
        )
        path = self.document(body=body)
        cmd = ("show", "knowledge.notas", "--project", "demo")
        headings = self.cli(*cmd, "--headings").stdout
        self.assertIn("Fuentes:", headings)
        self.assertIn("knowledge/demo/notas.md", headings)
        self.assertNotIn("Oculto", headings)
        self.assertNotIn("Primera sección", headings)
        ranges = re.findall(r"L(\d+)–L(\d+) · ## Detalle", headings)
        self.assertEqual(len(ranges), 2)
        raw_lines = path.read_text().splitlines()
        self.assertEqual(raw_lines[int(ranges[0][0]) - 1], "## Detalle")
        self.assertEqual(raw_lines[int(ranges[0][1]) - 1], "Subsección útil.")
        self.assertIn("ambiguo", self.cli(*cmd, "--section", "Detalle", ok=False).stderr)
        selected = self.cli(*cmd, "--section", "L" + ranges[0][0]).stdout
        self.assertIn("Subsección útil", selected)
        self.assertNotIn("Segunda sección", selected)
        self.assertIn("Fuentes:", selected)
        self.cli(*cmd, "--section", "Oculto", ok=False)
        self.assertIn("…", self.cli(*cmd, "--section", "Búsqueda", "--max-chars", "75").stdout)
        excerpt = self.cli("search", "marca tardía", "--project", "demo", "--excerpt").stdout
        self.assertIn("marca tardía extraordinaria", excerpt)
        self.assertIn("knowledge/demo/notas.md", excerpt)
        self.assertLess(len(excerpt), 700)
        self.cli("show", "knowledge.notas", "--project", "otro", "--headings", ok=False)
        self.assertIn("…", self.cli(*cmd, "--headings", "--max-chars", "12").stdout)

    def test_pending_scope_ambiguity_and_pagination(self):
        self.register()
        self.register("otro", "example-user/otro")
        self.add(proposal="La primera propuesta " * 40)
        self.add(candidate="segunda", target="knowledge/demo/segunda.md", proposal="Otra del mismo proyecto.")
        self.cli("pending", "add", "--id", "ajeno", "--project", "otro", "--target", "knowledge/otro/nota.md",
                 "--title", "Nota", "--text", "Contenido del otro proyecto.", "--source", "Prueba", "--reason", "Prueba")
        ambiguous = self.cli("pending", "list", ok=False)
        self.assertIn("varios proyectos", ambiguous.stderr)
        self.assertNotIn("ajeno", ambiguous.stdout + ambiguous.stderr)
        cmd = ("pending", "list", "--project", "demo", "--limit", "1")
        first = self.cli(*cmd).stdout
        self.assertIn("camara", first)
        self.assertIn("--offset 1", first)
        self.assertNotIn("ajeno", first)
        self.assertIn("segunda", self.cli(*cmd, "--offset", "1").stdout)
        self.assertIn("ajeno", self.cli("pending", "list", "--all").stdout)
        self.cli("pending", "review", "--project", "demo", "--id", "ajeno", ok=False)
        show = ("pending", "review", "--project", "demo", "--id", "camara")
        page = self.cli(*show, "--max-chars", "140").stdout
        offset = re.search(r"\[\+(\d+)\]", page)[1]
        self.assertEqual(page.split("\n[+")[0] + self.cli(*show, "--offset", offset).stdout, self.cli(*show).stdout)
        checkout = self.temp / "externo"
        checkout.mkdir()
        self.git("init", "-q", cwd=checkout)
        self.git("remote", "add", "origin", "https://github.com/example-user/demo.git", cwd=checkout)
        implicit = self.cli("pending", "list", cwd=checkout).stdout
        self.assertIn("camara", implicit)
        self.assertNotIn("ajeno", implicit)
        self.cli("project", "disable", "otro")
        self.assertNotIn("ajeno", self.cli("pending", "review", "--all").stdout)
        self.cli("pending", "list", "--project", "otro", ok=False)

    def external_checkout(self, name="trabajo", remote="example-user/demo"):
        checkout = self.temp / name
        checkout.mkdir()
        self.git("init", "-q", cwd=checkout)
        if remote:
            self.git("remote", "add", "origin", f"https://github.com/{remote}.git", cwd=checkout)
        return checkout

    def test_external_todo_scope_and_revalidation_without_registration(self):
        self.register()
        self.register("otro", "example-user/otro")
        for project, text in (("demo", "Trabajo de demo"), ("otro", "Trabajo ajeno")):
            self.cli("project", "new", project)
            path = self.repo / f"projects/{project}/TODO.md"
            path.write_text(path.read_text() + f"\n- [ ] **T-01** {text}.\n")
        checkout = self.external_checkout()
        nested = checkout / "subdir"
        nested.mkdir()
        self.assertIn("Trabajo de demo", self.cli("todo", "list", cwd=nested).stdout)
        self.assertIn("Trabajo de demo", self.cli("todo", "show", "--id", "T-01", "--project", "demo", cwd=nested).stdout)
        rejected = self.cli("todo", "show", "--id", "T-01", "--project", "otro", cwd=nested, ok=False)
        self.assertEqual(rejected.stdout, "")
        self.cli("todo", "list", ok=False)
        self.assertIn("Trabajo ajeno", self.cli("todo", "list", "--project", "otro").stdout)
        self.cli("todo", "close", "--id", "T-01", "--summary", "Se completó la comprobación de demo.", cwd=checkout)
        archive = ("todo", "archive", "--id", "T-01")
        preview = self.cli(*archive, "--dry-run", cwd=checkout).stdout
        approval = re.search(r"Huella del archivado: ([a-f0-9]{64})", preview)[1]
        self.cli("project", "disable", "demo")
        self.cli(*archive, "--approve", approval, cwd=checkout, ok=False)
        self.cli("todo", "show", "--project", "demo", "--id", "T-01", cwd=checkout, ok=False)
        self.assertFalse((self.repo / "knowledge/demo/history").exists())
        self.cli("project", "enable", "demo")
        preview = self.cli(*archive, "--dry-run", cwd=checkout).stdout
        approval = re.search(r"Huella del archivado: ([a-f0-9]{64})", preview)[1]
        self.cli(*archive, "--approve", approval, cwd=checkout)
        self.assertEqual(len(list((self.repo / "knowledge/demo/history").glob("*.md"))), 1)
        self.assertIn("- [ ]", (self.repo / "projects/otro/TODO.md").read_text())
        unknown = self.external_checkout("desconocido", "example-user/desconocido")
        before = (self.repo / "config.yaml").read_bytes()
        self.cli("todo", "list", "--project", "demo", cwd=unknown, ok=False)
        self.cli("pending", "list", cwd=unknown, ok=False)
        self.assertEqual((self.repo / "config.yaml").read_bytes(), before)

    def test_multiple_remotes_and_explicit_scope_only_disambiguates_authorized_records(self):
        self.register()
        self.register("compartido", "example-user/demo")
        self.cli("project", "add-repo", "demo", "--repo", "example-user/segundo")
        self.cli("project", "new", "demo")
        self.cli("project", "new", "compartido")
        self.document()
        checkout = self.external_checkout()
        for cmd in (("todo", "list"), ("pending", "list"), ("show", "knowledge.notas"), ("search", "capas")):
            self.assertIn("ambiguos", self.cli(*cmd, cwd=checkout, ok=False).stderr)
        self.assertIn("knowledge.notas", self.cli("search", "capas", "--project", "demo", cwd=checkout).stdout)
        self.git("remote", "add", "segunda", "git@github.com:example-user/segundo.git", cwd=checkout)
        self.assertIn("knowledge.notas", self.cli("context", cwd=checkout).stdout)
        self.cli("todo", "list", "--project", "compartido", cwd=checkout, ok=False)
        self.git("config", "remote.origin.pushurl", "https://github.com/example-user/no-autorizado.git", cwd=checkout)
        rejected = self.cli("show", "knowledge.notas", "--project", "demo", cwd=checkout, ok=False)
        self.assertEqual(rejected.stdout, "")
        self.cli("search", "capas", ok=False)
        self.cli("context", ok=False)

    def test_external_candidate_writes_cannot_escape_repository_scope(self):
        self.register()
        self.register("otro", "example-user/otro")
        checkout = self.external_checkout()
        other = self.external_checkout("copia-otra", "example-user/otro")
        add = ("pending", "add", "--title", "Nota", "--text", "Contenido comprobado.",
               "--source", "Prueba local", "--reason", "Prueba", "--verification", "confirmed")
        self.cli(*add, "--id", "propia", "--target", "knowledge/demo/propia.md", cwd=checkout)
        self.cli(*add, "--id", "ajena", "--target", "knowledge/otro/ajena.md", cwd=other)
        self.cli(*add, "--id", "traspaso", "--project", "otro", "--target", "knowledge/otro/traspaso.md", cwd=checkout, ok=False)
        self.cli("pending", "list", "--all", cwd=checkout, ok=False)
        self.cli("pending", "review", "--id", "ajena", cwd=checkout, ok=False)
        self.cli("pending", "consolidate", "--dry-run", ok=False)
        self.cli("pending", "consolidate", "--id", "propia", "--id", "ajena", "--dry-run", cwd=checkout, ok=False)
        self.cli("pending", "discard", "--id", "ajena", "--confirm", cwd=checkout, ok=False)
        self.cli("pending", "published", "--id", "ajena", "--confirm", cwd=checkout, ok=False)
        preview = self.cli("pending", "consolidate", "--dry-run", cwd=checkout).stdout
        self.assertIn("knowledge/demo/propia.md", preview)
        self.assertNotIn("knowledge/otro/ajena.md", preview)
        approval = re.search(r"Huella del lote: ([a-f0-9]{64})", preview)[1]
        self.cli("pending", "consolidate", "--approve", approval, cwd=other, ok=False)
        self.assertFalse((self.repo / "knowledge/demo/propia.md").exists())
        self.cli("pending", "consolidate", "--approve", approval, cwd=checkout)
        self.assertTrue((self.repo / "knowledge/demo/propia.md").exists())
        self.assertFalse((self.repo / "knowledge/otro/ajena.md").exists())
        self.cli("project", "disable", "demo")
        self.cli("pending", "discard", "--id", "propia", "--confirm", cwd=checkout, ok=False)
        self.assertTrue((self.repo / ".pending/propia.yaml").exists())
        self.cli("pending", "discard", "--id", "ajena", "--confirm", cwd=other)
        self.assertFalse((self.repo / ".pending/ajena.yaml").exists())

    def test_normalize_remote(self):
        for remote in (
            "Example-User/Demo", "git@github.com:Example-User/Demo.git",
            "https://github.com/Example-User/Demo/", "ssh://git@github.com:22/Example-User/Demo.git",
            "ssh://git@ssh.github.com:443/Example-User/Demo.git",
        ):
            self.assertEqual(normalize_repository(remote), "example-user/demo")
        self.assertEqual(
            normalize_repository("ssh://git@git.example.invalid/Group/Repo.git"),
            normalize_repository("https://git.example.invalid/Group/Repo.git"),
        )
        for remote in ("file:///tmp/Repo", "https://" + "name:synthetic@github.com/owner/repo", "../Repo"):
            with self.assertRaises(KBError):
                normalize_repository(remote)

    def test_register_list_show_resolve_and_disable(self):
        self.register(repo="git@github.com:Example-User/Demo.git")
        self.assertIn("demo", self.cli("project", "list", cwd=self.temp).stdout)
        self.assertIn("example-user/demo", self.cli("project", "show", "demo").stdout)
        self.cli("project", "register", "demo", "--repo", "example-user/otro", ok=False)
        external = self.temp / "carpeta con otro nombre"
        external.mkdir()
        self.git("init", "-q", cwd=external)
        self.git("remote", "add", "origin", "https://github.com/example-user/demo.git", cwd=external)
        self.assertEqual(self.cli("project", "resolve", "--path", str(external)).stdout, "demo\n")
        self.git("remote", "add", "otro", "git@github.com:example-user/otro.git", cwd=external)
        self.assertIn("ambiguos", self.cli("project", "resolve", "--path", str(external), ok=False).stderr)
        self.git("remote", "remove", "otro", cwd=external)
        self.cli("project", "disable", "demo")
        self.assertIn("deshabilitado", self.cli("project", "show", "demo").stdout)
        self.cli("project", "resolve", "--path", str(external), ok=False)
        self.cli("project", "enable", "demo")
        self.cli("project", "resolve", "--path", str(external))

    def test_local_project_mapping_only_without_remotes(self):
        self.cli("project", "register", "demo")
        self.assertIn("Sin repositorios asociados", self.cli("project", "show", "demo").stdout)
        self.cli("project", "new", "demo")
        self.assertIn("project.demo.context", self.cli(
            "show", "project.demo.context", "--project", "demo", "--include-unverified",
        ).stdout)
        external = self.temp / "copia auxiliar"
        external.mkdir()
        self.git("init", "-q", cwd=external)
        self.write("config.local.yaml", f"paths:\n  demo: '{external}'\n")
        self.assertEqual(self.cli("project", "resolve", "--path", str(external)).stdout.strip(), "demo")
        self.git("remote", "add", "origin", "https://github.com/example-user/otro.git", cwd=external)
        self.cli("project", "resolve", "--path", str(external), ok=False)

    def test_multi_repository_registration_and_resolution(self):
        self.cli("project", "register", "toolkits", "--repo", "https://github.com/example-user/uno.git",
                 "--repo", "git@github.com:example-user/dos.git")
        self.cli("project", "add-repo", "toolkits", "--repo", "example-user/tres")
        listing = self.cli("project", "list").stdout
        for repository in ("uno", "dos", "tres"):
            self.assertIn(f"example-user/{repository}", listing)
            checkout = self.temp / repository
            checkout.mkdir()
            self.git("init", "-q", cwd=checkout)
            self.git("remote", "add", "origin", f"git@github.com:example-user/{repository}.git", cwd=checkout)
            self.assertEqual(self.cli("project", "resolve", "--path", str(checkout)).stdout, "toolkits\n")

        self.register("individual", "example-user/tres")
        shared_checkout = self.temp / "tres"
        result = self.cli("project", "resolve", "--path", str(shared_checkout), ok=False)
        self.assertIn("ambiguos", result.stderr)
        self.git("remote", "add", "otro", "git@github.com:example-user/dos.git", cwd=shared_checkout)
        self.assertEqual(self.cli("project", "resolve", "--path", str(shared_checkout)).stdout, "toolkits\n")

    def test_legacy_repository_can_be_extended_without_duplicates(self):
        path = self.repo / "config.yaml"
        config = read_yaml(path.read_text())
        config["projects"]["demo"] = {
            "name": "Demo", "enabled": True, "repository": "git@github.com:Example-User/Demo.git",
        }
        path.write_text(dump_yaml(config))
        self.assertIn("Repositorio: example-user/demo", self.cli("project", "show", "demo").stdout)
        self.cli("project", "add-repo", "demo", "--repo", "example-user/dos", "--repo", "example-user/tres")
        updated = path.read_text()
        data = read_yaml(updated)["projects"]["demo"]
        self.assertNotIn("repository", data)
        self.assertEqual(data["repositories"], ["example-user/demo", "example-user/dos", "example-user/tres"])
        self.cli("project", "add-repo", "demo", "--repo", "https://github.com/example-user/dos.git")
        self.assertEqual(path.read_text(), updated)

    def test_project_file_creation_does_not_replace_content(self):
        self.register()
        self.cli("project", "new", "demo")
        folder = self.repo / "projects/demo"
        self.assertEqual(
            {path.name for path in folder.glob("*.md")},
            {"CONTEXT.md", "ARCHITECTURE.md", "STATUS.md", "ROADMAP.md", "CONVENTIONS.md", "TODO.md"},
        )
        self.assertIn("project.demo.todo", (folder / "TODO.md").read_text())
        self.cli("show", "project.demo.todo", ok=False)
        self.assertIn("Tareas e ideas", self.cli("show", "project.demo.todo", "--include-unverified").stdout)
        entry = folder / "CONTEXT.md"
        self.assertIn("project.demo.context", entry.read_text())
        entry.write_text(entry.read_text() + "\nInformación adicional.\n")
        self.cli("project", "new", "demo")
        self.assertIn("Información adicional.", entry.read_text())
        self.cli("index")
        self.cli("validate")

    def test_unauthorized_project_never_exposes_knowledge(self):
        self.document()
        self.cli("search", "cámara", "--project", "demo", ok=False)
        self.cli("show", "knowledge.notas", ok=False)
        self.add(ok=False)
        self.cli("project", "new", "demo", ok=False)
        self.register()
        other = self.temp / "proyecto desconocido"
        other.mkdir()
        self.git("init", "-q", cwd=other)
        self.cli("show", "knowledge.notas", cwd=other, ok=False)
        self.cli("project", "disable", "demo")
        self.cli("context", "--project", "demo", ok=False)
        self.cli("show", "knowledge.notas", ok=False)
        self.add(ok=False)
        self.cli("index")
        self.cli("validate")

    def test_parsing_validation_and_duplicate_ids(self):
        self.register()
        from records import parse_document
        config = read_yaml((self.repo / "config.yaml").read_text())
        path = self.document()
        doc = parse_document("knowledge/demo/notas.md", path.read_text(), config)
        self.assertEqual(doc.id, "knowledge.notas")
        self.assertEqual(doc.body, "Las capas estáticas se agrupan.")
        for invalid in (
            path.read_text().replace("status: active", "status: active\nstatus: draft"),
            path.read_text().replace("status: active", "status: inexistente"),
            path.read_text().replace("2026-12-11", "2026-02-31"),
            path.read_text().replace("type: test", "type: assistant"),
            path.read_text().replace("projects:", "proyectos:"),
        ):
            with self.assertRaises(KBError):
                parse_document("knowledge/demo/notas.md", invalid, config)
        self.document("knowledge/demo/duplicado.md")
        self.assertIn("duplicado", self.cli("validate", ok=False).stderr)
        self.cli("index", ok=False)
        self.cli("show", "knowledge.notas", ok=False)

    def test_knowledge_requires_a_registered_project_directory(self):
        self.register()
        self.register("otro", "example-user/otro")
        loose = self.document("knowledge/suelta.md", "knowledge.suelta")
        misplaced = self.document("knowledge/otro/ajena.md", "knowledge.ajena")
        asset = self.write("knowledge/adjunto.bin", "datos\0")
        result = self.cli("validate", ok=False).stderr
        self.assertIn("knowledge/suelta.md: Guarda las notas en knowledge/PROJECT_ID/", result)
        self.assertIn("knowledge/otro/ajena.md: projects debe incluir", result)
        self.assertIn("knowledge/adjunto.bin: guarda el archivo en knowledge/PROJECT_ID/", result)
        for path in (loose, misplaced, asset):
            path.unlink()

        self.add(target="knowledge/suelta.md", ok=False)
        self.add(target="knowledge/otro/nueva.md", ok=False)
        shared = "knowledge/otro/detalles/compartida.md"
        self.document(shared, "knowledge.compartida", projects=["otro", "demo"])
        self.cli("index")
        for project in ("demo", "otro"):
            result = self.cli("show", "knowledge.compartida", "--project", project).stdout
            self.assertIn(shared, result)
        self.add(target=shared)
        _, diff = self.approval()
        self.assertIn(shared, diff)
        self.cli("validate")

    def test_validate_references_and_relative_links(self):
        self.register()
        self.document("knowledge/demo/nota con espacios.md", "knowledge.nota")
        self.document(related=["knowledge.nota"], body="[Nota](nota%20con%20espacios.md#encabezado)")
        self.cli("index")
        self.cli("validate")
        self.document(
            related=["knowledge.ausente"],
            body="[Incorrecto](../ausente.md)\n[Exterior](https://example.invalid/sin-conexion)\n"
            "[Referencia]: falta.md\n\n" + chr(96) * 3 + "\n[Ignorado](ejemplo.md)\n" + chr(96) * 3,
        )
        result = self.cli("validate", ok=False)
        self.assertIn("referencia interna", result.stderr)
        self.assertIn("ausente.md", result.stderr)
        self.assertIn("falta.md", result.stderr)
        self.assertNotIn("ejemplo.md", result.stderr)
        self.assertNotIn("sin-conexion", result.stderr)

    def test_filtering_and_text_search(self):
        self.register()
        self.register("otro", "example-user/otro")
        self.document(identifier="knowledge.activo")
        self.document("knowledge/otro/otro.md", "knowledge.otro", "otro")
        self.document("knowledge/demo/borrador.md", "knowledge.borrador", verification="unverified", status="draft")
        self.document("knowledge/demo/disputado.md", "knowledge.disputado", verification="disputed")
        self.document("knowledge/demo/archivado.md", "knowledge.archivado", status="archived")
        self.document(
            "projects/demo/decisions/antiguo.md", "knowledge.sustituido", type="adr", status="deprecated",
            decision_status="superseded",
        )
        self.document("knowledge/demo/etiqueta.md", "knowledge.tecnica", title="Técnica", tags=["renderizado"])
        self.assertIn("knowledge.tecnica", self.cli("search", "renderizado", "--project", "demo").stdout)
        self.assertIn("knowledge.activo", self.cli("search", "CAPAS", "--project", "demo").stdout)
        output = self.cli("search", "camara isometrica", "--project", "demo").stdout
        self.assertIn("knowledge.activo", output)
        for excluded in ("otro", "borrador", "disputado", "archivado", "sustituido"):
            self.assertNotIn(f"[knowledge.{excluded}]", output)
        self.assertIn("knowledge.borrador", self.cli(
            "show", "knowledge.borrador", "--include-unverified",
        ).stdout)

    def test_only_current_verified_documents_and_accepted_adrs_are_ordinary_context(self):
        self.register()
        self.document("knowledge/demo/obsoleto.md", "knowledge.obsoleto", status="deprecated")
        for decision in ("proposed", "accepted"):
            self.document(
                f"projects/demo/decisions/{decision}.md", f"project.demo.adr.{decision}",
                type="adr", decision_status=decision,
            )
        self.cli("index")
        index = (self.repo / "projects/demo/INDEX.md").read_text()
        for output in (index, self.cli("context", "--project", "demo").stdout,
                       self.cli("search", "cámara", "--project", "demo", "--include-unverified").stdout):
            self.assertIn("project.demo.adr.accepted", output)
            self.assertNotIn("project.demo.adr.proposed", output)
            self.assertNotIn("knowledge.obsoleto", output)
        for identifier in ("project.demo.adr.proposed", "knowledge.obsoleto"):
            self.cli("show", identifier, ok=False)
            self.assertIn(identifier, self.cli("show", identifier, "--include-inactive").stdout)
        self.cli("project", "disable", "demo")
        self.cli("show", "knowledge.obsoleto", "--include-inactive", ok=False)

    def test_retrieval_shows_evidence_within_character_budget(self):
        self.register()
        self.document()
        context = self.cli("context", "--project", "demo").stdout
        self.assertIn("Fuentes: test · Prueba de integración de cámara", context)
        self.document(sources=[
            {"type": "test", "reference": "Prueba de integración de cámara"},
            {"type": "repository", "reference": "Módulo de cámara y revisión registrada"},
        ], body="Cámara " * 200)
        for args in (("search", "cámara", "--project", "demo"), ("show", "knowledge.notas")):
            output = self.cli(*args).stdout
            self.assertIn("test · Prueba de integración de cámara", output)
            self.assertIn("repository · Módulo de cámara y revisión registrada", output)
            small = self.cli(*args, "--max-chars", "185").stdout
            self.assertLessEqual(len(small), 185)
            self.assertIn("Fuentes:", small)
            self.assertIn("…", small)
            self.assertLessEqual(len(self.cli(*args, "--max-chars", "5").stdout), 5)

    def test_retrieval_limits_include_metadata_and_notice(self):
        self.register()
        for index in range(5):
            self.document(f"knowledge/demo/nota-{index}.md", f"knowledge.nota-{index}")
        result = self.cli("context", "--project", "demo").stdout
        self.assertEqual(result.count("[knowledge."), 3)
        self.assertIn("omitió", result)
        self.document("knowledge/demo/nota-0.md", "knowledge.nota-0", body="A" * 8000)
        for limit in (1, 60, 130, 300, 6000):
            output = self.cli("context", "--project", "demo", "--max-chars", str(limit)).stdout
            self.assertLessEqual(len(output), limit)
            self.assertIn("…", output)
        config = self.repo / "config.yaml"
        config.write_text(config.read_text().replace("max_documents: 3", "max_documents: 1").replace(
            "max_chars: 6000", "max_chars: 240",
        ).replace("allow_explicit_override: true", "allow_explicit_override: false"))
        result = self.cli("context", "--project", "demo").stdout
        self.assertLessEqual(len(result), 240)
        self.assertEqual(result.count("[knowledge."), 1)
        self.cli("context", "--project", "demo", "--max-chars", "9000", ok=False)

    def test_index_deterministic_and_check_read_only(self):
        self.register()
        self.document("knowledge/demo/z.md", "knowledge.z")
        self.document("knowledge/demo/a con espacio.md", "knowledge.a")
        before = (self.repo / "INDEX.md").read_bytes()
        self.cli("index", "--check", ok=False)
        self.assertEqual((self.repo / "INDEX.md").read_bytes(), before)
        self.cli("index")
        self.assertIn("projects/demo/INDEX.md", (self.repo / "INDEX.md").read_text())
        self.assertNotIn("knowledge.a", (self.repo / "INDEX.md").read_text())
        after = (self.repo / "projects/demo/INDEX.md").read_text()
        self.assertLess(after.index("knowledge.a"), after.index("knowledge.z"))
        self.assertIn("a%20con%20espacio.md", after)
        self.cli("index")
        self.cli("index", "--check")
        self.assertEqual((self.repo / "projects/demo/INDEX.md").read_text(), after)

    def test_project_and_topic_indexes_preserve_scope_without_duplicate_rows(self):
        self.register()
        self.register("otro", "example-user/otro")
        self.register("vacio", "example-user/vacio")
        config_path = self.repo / "config.yaml"
        config = read_yaml(config_path.read_text())
        config["projects"]["demo"]["index_topics"] = ["arte", "arte/camara", "vacio"]
        config["projects"]["vacio"]["index_topics"] = ["ideas"]
        config_path.write_text(dump_yaml(config))
        shared = "knowledge/demo/arte/camara/nota.md"
        self.document(shared, "knowledge.compartida", projects=["demo", "otro"])
        self.document("knowledge/demo/arte/render.md", "knowledge.render")
        self.document("knowledge/vacio/ideas/borrador.md", "knowledge.no-vigente", project="vacio", status="draft")
        self.cli("index")
        project = (self.repo / "projects/demo/INDEX.md").read_text()
        topic = (self.repo / "knowledge/demo/arte/INDEX.md").read_text()
        leaf = self.repo / "knowledge/demo/arte/camara/INDEX.md"
        self.assertIn("arte/INDEX.md", project)
        self.assertNotIn("knowledge.render", project)
        self.assertIn("camara/INDEX.md", topic)
        self.assertNotIn("knowledge.compartida", topic)
        original = leaf.read_bytes()
        self.assertIn(b"knowledge.compartida", original)
        self.assertIn(shared, (self.repo / "projects/otro/INDEX.md").read_text())
        self.assertIn("projects/vacio/INDEX.md", (self.repo / "INDEX.md").read_text())
        empty_page = (self.repo / "projects/vacio/INDEX.md").read_text()
        self.assertIn("Todavía no hay conocimiento vigente.", empty_page)
        self.assertNotIn("knowledge.no-vigente", empty_page)
        self.assertFalse((self.repo / "knowledge/vacio/ideas/INDEX.md").exists())
        self.assertFalse((self.repo / "knowledge/demo/vacio/INDEX.md").exists())
        self.cli("validate")
        self.git("add", "--all")
        leaf.unlink()
        self.assertIn("faltante", self.cli("validate", ok=False).stderr)
        self.cli("validate", "--staged")
        self.git("add", "-u", "--", str(leaf.relative_to(self.repo)))
        self.assertIn("faltante", self.cli("validate", "--staged", ok=False).stderr)
        self.cli("index")
        self.assertEqual(leaf.read_bytes(), original)
        self.cli("project", "disable", "otro")
        self.assertIn("huérfano", self.cli("validate", ok=False).stderr)
        self.cli("index")
        self.assertFalse(leaf.exists())
        self.assertFalse((self.repo / "projects/otro/INDEX.md").exists())
        self.cli("validate")

    def test_retrieval_reserves_body_space_and_warns_without_showing_invalid_files(self):
        self.register()
        self.register("otro", "example-user/otro")
        self.document(body="Contexto " * 120 + "HALLAZGO TARDÍO explica el resultado.", sources=[
            {"type": "test", "reference": "Referencia larga " * 150},
            {"type": "test", "reference": "Hallazgo tardío · prueba de aceptación"},
        ])
        self.document("knowledge/demo/duplicado-a.md", "knowledge.duplicada")
        self.document("knowledge/demo/duplicado-b.md", "knowledge.duplicada")
        self.write("knowledge/otro/dato-ajeno.md", "Contenido fuera del ámbito.")
        command = ("search", "hallazgo tardío", "--project", "demo", "--max-chars")
        output = self.cli(*command, "350").stdout
        self.assertLessEqual(len(output), 350)
        self.assertIn("HALLAZGO TARDÍO explica", output)
        self.assertIn("prueba de aceptación", output)
        self.assertIn("IDs duplicados", output)
        self.assertNotIn("dato-ajeno", output)
        self.assertNotIn("knowledge.duplicada", output)
        self.assertEqual(self.cli(*command, "1").stdout, "⚠")

    def test_project_delete_previews_and_preserves_shared_notes(self):
        self.register()
        self.register("otro", "example-user/otro")
        owned = self.document()
        shared = self.document("knowledge/otro/compartida.md", "knowledge.compartida", projects=["otro", "demo"])
        self.add()
        self.cli("project", "new", "demo")
        self.cli("index")
        protected = self.document("knowledge/demo/protegida.md", "knowledge.protegida", projects=["demo", "otro"])
        self.assertIn("mueve el archivo compartido", self.cli("project", "delete", "demo", ok=False).stderr)
        self.assertTrue(protected.exists())
        protected.unlink()
        preview = self.cli("project", "delete", "demo").stdout
        for path in ("projects/demo/CONTEXT.md", "knowledge/demo/notas.md", ".pending/camara.yaml"):
            self.assertIn(path, preview)
        approval = re.search(r"Huella del borrado: ([a-f0-9]{64})", preview)[1]
        self.assertTrue(owned.exists())
        self.cli("project", "delete", "demo", "--approve", "inválida", ok=False)
        self.assertTrue(owned.exists())
        self.cli("project", "delete", "demo", "--approve", approval)
        self.assertFalse(owned.exists())
        self.assertFalse((self.repo / ".pending/camara.yaml").exists())
        self.assertIn("knowledge.compartida", shared.read_text())
        self.assertNotIn("  - demo", shared.read_text())
        self.cli("validate")

    def test_candidate_revisions_require_the_original_id_and_fresh_approval(self):
        self.register()
        target = "knowledge/demo/notas.md"
        doc = self.document(status="draft", verification="unverified", sources=[])
        candidate = self.repo / ".pending/camara.yaml"
        verification = {"verification": "unverified"}
        self.add(target=target, **verification)
        original = candidate.read_bytes()
        self.assertIn("idéntico", self.add(candidate="alias", target=target, **verification).stdout)
        self.assertEqual(candidate.read_bytes(), original)
        approval, _ = self.approval("--id", "camara")

        source = "Segunda prueba de cámara"
        result = self.add(candidate="alias", target=target, source=source, **verification, ok=False)
        self.assertIn("--id camara --replace", result.stderr)
        self.assertEqual(candidate.read_bytes(), original)
        self.add(target=target, source=source, **verification, replace=True)
        self.assertIn(source, self.cli("pending", "review", "--id", "camara").stdout)
        self.cli("pending", "consolidate", "--id", "camara", "--approve", approval, ok=False)

        self.add(target=target, source=source, ok=False)
        self.add(target=target, source=source, replace=True)
        self.assertEqual(read_yaml(candidate.read_text())["verification"], "confirmed")
        approval, _ = self.approval("--id", "camara")

        doc.write_text(doc.read_text() + "\nCambio en la versión base.\n")
        self.add(target=target, source=source, ok=False)
        self.add(target=target, source=source, replace=True)
        updated_approval, diff = self.approval("--id", "camara")
        self.assertNotEqual(updated_approval, approval)
        self.assertIn(source, diff)
        self.cli("pending", "consolidate", "--id", "camara", "--approve", updated_approval)
        body = doc.read_text()
        self.assertEqual(body.count("Renderizar desde una cámara fija."), 1)
        self.assertIn("status: draft", body)
        self.assertIn("verification: unverified", body)

    def test_todo_review_limits_output_and_ignores_fenced_checkboxes(self):
        self.register()
        self.cli("project", "new", "demo")
        path = self.repo / "projects/demo/TODO.md"
        path.write_text(path.read_text() + (
            "\n```markdown\n- [x] **FANTASMA** Ejemplo sin ejecutar.\n```\n\n"
            "- [ ] **ABIERTA** Preparar una prueba.\n"
            "\n      - [x] **CODIGO** Ejemplo de código indentado.\n"
            "- [X] **KB-17** Probar la integración.\n"
            "  " + "Descripción larga. " * 900 + "\n"
            "- [x] **KB-18** Verificar los enlaces.\n"
        ))
        result = self.cli("todo", "review", "--project", "demo", "--limit", "1", "--max-chars", "150").stdout
        self.assertLessEqual(len(result), 150)
        self.assertIn("[KB-17]", result)
        self.assertNotIn("FANTASMA", result)
        self.assertNotIn("[KB-18]", result)
        result = self.cli("todo", "review", "--project", "demo", "--id", "KB-18").stdout
        self.assertIn("Verificar los enlaces", result)
        self.cli("todo", "review", "--project", "demo", "--id", "FANTASMA", ok=False)
        self.cli("todo", "review", "--project", "demo", "--id", "CODIGO", ok=False)

    def test_todo_review_offsets_continue_without_repeating_characters(self):
        self.register()
        self.cli("project", "new", "demo")
        path = self.repo / "projects/demo/TODO.md"
        path.write_text(path.read_text() + "\n- [x] **EXTENSA** " + "Información útil. " * 11 + "\n")
        command = ("todo", "review", "--project", "demo", "--id", "EXTENSA")
        whole = self.cli(*command).stdout.removesuffix("\n")
        result = ""
        offset = 0
        while offset < len(whole):
            page = self.cli(*command, "--max-chars", "53", "--offset", str(offset)).stdout
            self.assertLessEqual(len(page), 53)
            continuation = re.search(r"\n\[\+(\d+)\]\n$", page)
            if not continuation:
                result += page.removesuffix("\n")
                break
            result += page[:continuation.start()]
            offset = int(continuation[1])
            self.assertEqual(offset, len(result))
        self.assertEqual(result, whole)
        self.assertEqual(self.cli(*command, "--max-chars", "1", "--offset", "53").stdout, "…")
        self.cli(*command, "--offset", "1000", ok=False)
        self.cli("todo", "review", "--project", "demo", "--offset", "1", ok=False)

    def test_todo_close_updates_summary_and_keeps_one_empty_marker_across_cycles(self):
        self.register()
        self.cli("project", "new", "demo")
        path = self.repo / "projects/demo/TODO.md"
        marker = "No hay tareas abiertas."
        path.write_text(path.read_text() + (
            f"\n{marker}\n\n{marker}\n\n- [ ] **PRIMERA** La primera tarea.\n"
            "- [ ] **SEGUNDA** La segunda tarea.\n"
        ))
        command = ("todo", "close", "--project", "demo")
        before = path.read_text()
        self.cli(*command, "--id", "PRIMERA", "--summary", "  ", ok=False)
        self.cli(*command, "--id", "AUSENTE", "--summary", "Resumen válido.", ok=False)
        self.assertEqual(path.read_text(), before)
        self.cli(*command, "--id", "PRIMERA", "--summary", "Primer resultado.", "--evidence", "Prueba inicial")
        self.assertIn("- [x] **PRIMERA**", path.read_text())
        self.assertNotIn(marker, path.read_text())
        self.cli(*command, "--id", "PRIMERA", "--summary", "Resultado actualizado.")
        self.assertNotIn("Primer resultado.", path.read_text())
        self.assertIn("Evidencia: Prueba inicial", path.read_text())
        self.cli(*command, "--id", "SEGUNDA", "--summary", "Segunda tarea cerrada.")
        self.assertEqual(path.read_text().count(marker), 1)

        archive = ("todo", "archive", "--project", "demo", "--id")
        for task_id in ("PRIMERA", "SEGUNDA"):
            preview = self.cli(*archive, task_id, "--dry-run").stdout
            digest = re.search(r"Huella del archivado: ([a-f0-9]{64})", preview)[1]
            self.cli(*archive, task_id, "--approve", digest)
            self.assertEqual(path.read_text().count(marker), 1)
            self.assertEqual(path.read_text().count("[Historial de tareas]"), 1)
        path.write_text(path.read_text() + "\n- [ ] **TERCERA** Otra tarea.\n- [ ] **CUARTA** Sigue abierta.\n")
        self.cli(*command, "--id", "TERCERA", "--summary", "Se cerró la primera tarea del nuevo ciclo.")
        self.assertNotIn(marker, path.read_text())
        self.assertIn("[Historial de tareas]", path.read_text())

    def test_todo_preserves_ordered_subtasks_and_checkbox_like_code(self):
        self.register()
        self.cli("project", "new", "demo")
        path = self.repo / "projects/demo/TODO.md"
        path.write_text(path.read_text() + (
            "\n- [x] **PADRE** Contiene tareas anidadas.\n"
            "    1. Subgrupo ordenado.\n"
            "       - [ ] **NIETA** Pendiente en un grupo sin casilla.\n"
            "    2. [ ] **ORDENADA** Subtarea de cuatro espacios.\n"
            "- [x] **DUDOSA** El texto ambiguo debe quedarse en el TODO.\n"
            "      - [ ] **AMBIGUA** Casilla con sangría fuera de una lista confirmada.\n"
            "- [x] **COMPUESTA** Conserva las casillas con varios marcadores en una línea.\n"
            "  - - [ ] **EN-LINEA** Subtarea de una lista compuesta.\n"
            "- [x] **CODIGO-PADRE** Conserva el ejemplo indentado.\n\n"
            "      - [x] **EJEMPLO** Casilla de código.\n"
        ))
        summarize = ("todo", "summarize", "--project", "demo", "--id")
        for task_id in ("PADRE", "DUDOSA", "COMPUESTA", "CODIGO-PADRE"):
            self.cli(*summarize, task_id, "--summary", "Resultado preparado para revisión.")
        archive = ("todo", "archive", "--project", "demo", "--id")
        close = ("todo", "close", "--project", "demo", "--id")
        before = path.read_text()
        self.assertIn("subtareas", self.cli(*close, "PADRE", "--summary", "Cierre", ok=False).stderr)
        self.assertIn("subtareas", self.cli(*archive, "PADRE", "--dry-run", ok=False).stderr)
        for task_id in ("DUDOSA", "COMPUESTA", "CODIGO-PADRE"):
            self.assertIn("revisión manual", self.cli(*archive, task_id, "--dry-run", ok=False).stderr)
        for task_id in ("AMBIGUA", "EN-LINEA", "EJEMPLO"):
            self.cli(*close, task_id, "--summary", "Cierre inválido.", ok=False)
        self.assertEqual(path.read_text(), before)
        for task_id in ("NIETA", "ORDENADA"):
            self.cli(*close, task_id, "--summary", "Subtarea cerrada.")
        self.assertIn("       - [x] **NIETA**", path.read_text())
        self.assertIn("    2. [x] **ORDENADA**", path.read_text())
        self.assertIn("      - [x] **EJEMPLO** Casilla de código.", path.read_text())
        self.cli(*archive, "PADRE", "--dry-run", ok=False)

    def test_todo_archive_is_reviewed_and_cannot_overwrite_or_lose_tasks(self):
        self.register()
        self.cli("project", "new", "demo")
        path = self.repo / "projects/demo/TODO.md"
        path.write_text(path.read_text() + (
            "\n- [x] **PADRE** Conservar hasta cerrar su subtarea.\n"
            "  - [ ] **HIJA** Subtarea abierta.\n"
            "- [x] **KB-17** Probar la integración.\n"
            "  Detalle de la tarea multilínea.\n"
            "- [x] **KB-18** Espera un resumen.\n"
        ))
        self.cli("todo", "archive", "--project", "demo", "--id", "KB-18", "--dry-run", ok=False)
        self.cli("todo", "summarize", "--project", "demo", "--id", "PADRE", "--summary", "Se conserva la tarea padre.")
        self.cli("todo", "archive", "--project", "demo", "--id", "PADRE", "--dry-run", ok=False)
        summary = "Se comprobó la integración con una prueba reproducible."
        self.cli("todo", "summarize", "--project", "demo", "--id", "KB-17", "--summary", summary,
                 "--evidence", "Prueba de integración")
        before = path.read_text()
        command = ("todo", "archive", "--project", "demo", "--id", "KB-17")
        preview = self.cli(*command, "--dry-run").stdout
        archive = self.repo / re.search(r"Archivo del lote · ([^\n]+)", preview)[1]
        digest = re.search(r"Huella del archivado: ([a-f0-9]{64})", preview)[1]
        self.assertIn(summary, preview)
        self.assertNotIn("Detalle de la tarea multilínea", preview)
        self.assertFalse(archive.exists())
        self.assertEqual(path.read_text(), before)
        path.write_text(before + "\nCambio posterior.\n")
        rejected = self.cli(*command, "--approve", digest, ok=False)
        self.assertEqual(rejected.stdout, "")
        self.assertFalse(archive.exists())
        path.write_text(before)
        archive.parent.mkdir(parents=True)
        archive.write_text("Archivo preexistente.")
        self.cli(*command, "--approve", digest, ok=False)
        self.assertEqual(archive.read_text(), "Archivo preexistente.")
        archive.unlink()
        applied = self.cli(*command, "--approve", digest).stdout
        self.assertIn("KB-17", applied)
        self.assertIn(archive.name, applied)
        self.assertNotIn(summary, applied)
        self.assertNotIn("Huella del archivado", applied)
        self.assertIn("status: archived", archive.read_text())
        self.assertIn("Prueba de integración", archive.read_text())
        self.assertNotIn("Detalle de la tarea multilínea", archive.read_text())
        self.assertIn("Subtarea abierta", path.read_text())
        self.assertIn("Espera un resumen", path.read_text())
        self.assertIn("../../knowledge/demo/history/", path.read_text())
        self.assertNotIn("**KB-17**", path.read_text())
        self.cli(*command, "--approve", digest, ok=False)
        self.assertEqual(list(archive.parent.glob("*.md")), [archive])
        self.cli("validate")

    def test_promotion_and_metadata_only_consolidation(self):
        self.register()
        self.cli("project", "new", "demo")
        draft = self.repo / "projects/demo/CONTEXT.md"
        target = "projects/demo/CONTEXT.md"
        draft.write_text(draft.read_text() + "\nEvidencia de funcionamiento.\n")
        self.add(target=target, proposal="Evidencia de funcionamiento.")
        approval, diff = self.approval("--id", "camara")
        self.assertIn("Prueba de cámara", diff)
        self.assertNotIn("+Evidencia de funcionamiento.", diff)
        self.cli("pending", "consolidate", "--id", "camara", "--approve", approval)
        self.assertIn("status: draft", draft.read_text())
        self.assertIn("verification: unverified", draft.read_text())
        self.cli("show", "project.demo.context", ok=False)
        self.cli(
            "pending", "add", "--promote", "--id", "promocion", "--project", "demo", "--target", target,
            "--source-type", "test", "--source", "Revisión completa de la ficha",
            "--reason", "Validar toda la ficha",
        )
        approval, diff = self.approval("--id", "promocion")
        self.assertIn("+status: active", diff)
        self.assertIn("+verification: confirmed", diff)
        self.assertIn("projects/demo/INDEX.md", diff)
        self.assertIn("status: draft", draft.read_text())
        self.cli("pending", "consolidate", "--id", "promocion", "--approve", approval)
        self.assertEqual(draft.read_text().count("Evidencia de funcionamiento."), 1)
        self.assertIn("Revisión completa de la ficha", self.cli("show", "project.demo.context").stdout)
        self.assertIn("ya está", self.cli("pending", "consolidate", "--project", "demo", "--dry-run").stdout)
        self.stage_valid_repo()
        self.git("commit", "-qm", "Promoción y evidencia publicadas")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.cli("pending", "published", "--id", "camara", "--id", "promocion", "--confirm")

    def test_prevent_traversal_and_symbolic_paths(self):
        self.register()
        self.cli("project", "new", "../fuera", ok=False)
        self.add(target="knowledge/../../fuera.md", ok=False)
        self.add(target="knowledge/demo/venv/nota.md", ok=False)
        self.add(candidate="../fuera", ok=False)
        outside = self.temp / "fuera"
        outside.mkdir()
        (self.repo / "knowledge").symlink_to(outside, target_is_directory=True)
        self.add(ok=False)
        (self.repo / "projects").symlink_to(outside, target_is_directory=True)
        self.cli("project", "new", "demo", ok=False)
        (self.repo / ".pending").symlink_to(outside, target_is_directory=True)
        self.cli("pending", "list", ok=False)
        self.assertEqual(list(outside.iterdir()), [])

    def test_pending_candidates_deduplicate_and_do_not_leak_into_context(self):
        self.register()
        self.add()
        duplicate = self.add(candidate="duplicado")
        self.assertIn("Ya existe", duplicate.stdout)
        self.assertEqual(len(list((self.repo / ".pending").glob("*.yaml"))), 1)
        self.assertIn("camara", self.cli("pending", "list").stdout)
        self.assertIn("Prueba de cámara", self.cli("pending", "review").stdout)
        self.cli("show", "pending.camara", ok=False)
        self.assertIn("sin consolidar", self.cli("show", "pending.camara", "--include-pending").stdout)
        self.assertNotIn("cámara fija", self.cli("context", "--project", "demo").stdout)
        self.add(proposal="Comparar dos perspectivas.", ok=False)
        self.add(proposal="Comparar dos perspectivas.", replace=True)
        self.assertIn("dos perspectivas", self.cli("pending", "review").stdout)
        self.git("check-ignore", "--quiet", ".pending/camara.yaml")
        self.cli("project", "disable", "demo")
        self.add(ok=False)
        self.assertNotIn("dos perspectivas", self.cli("pending", "review").stdout)

    def test_consolidation_dry_run_approval_and_retry(self):
        self.register()
        self.add()
        self.add(candidate="otra", target="knowledge/demo/perspectiva.md", proposal="Limitar la perspectiva.")
        before = {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file() and ".git" not in path.relative_to(self.repo).parts}
        approval, diff = self.approval()
        self.assertIn("knowledge/demo/camara.md", diff)
        self.assertIn("INDEX.md", diff)
        rejected = self.cli("pending", "consolidate", "--project", "demo", "--approve", "huella-inválida", ok=False)
        self.assertEqual(rejected.stdout, "")
        after = {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file() and ".git" not in path.relative_to(self.repo).parts}
        self.assertEqual(after, before)
        applied = self.cli("pending", "consolidate", "--project", "demo", "--approve", approval).stdout
        self.assertIn("knowledge/demo/camara.md", applied)
        self.assertNotIn("Renderizar desde", applied)
        self.assertNotIn("Huella del lote", applied)
        self.assertIn("cámara fija", self.cli("show", "knowledge.demo-camara").stdout)
        self.cli("validate")
        self.assertTrue((self.repo / ".pending/camara.yaml").exists())
        self.assertIn("ya está", self.cli("pending", "consolidate", "--project", "demo", "--dry-run").stdout)

    def test_consolidation_stale_or_conflicting_proposals(self):
        self.register()
        existing = self.document()
        self.add(target="knowledge/demo/notas.md")
        older_hash, _ = self.approval()
        self.add(candidate="otro", target="knowledge/demo/notas.md", proposal="Usar otra cámara.")
        result = self.cli("pending", "consolidate", "--project", "demo", "--dry-run", ok=False)
        self.assertIn("dos propuestas", result.stderr)
        existing.write_text(existing.read_text() + "\nModificación intermedia.\n")
        result = self.cli("pending", "consolidate", "--id", "camara", "--approve", older_hash, ok=False)
        self.assertIn("ha cambiado", result.stderr)
        self.assertNotIn("Renderizar desde", existing.read_text())

    def test_section_replacement_requires_review_and_preserves_surrounding_content(self):
        self.register()
        path = self.document(body=(
            "# Cámara\n\n~~~md\n## Configuración\n~~~\n\n"
            "## Configuración\n\nModo anterior.\n\n### Ajustes\n\nAjustes antiguos.\n\n"
            "## Validación\n\nPrueba conservada."
        ))
        before = path.read_text()
        self.add(target="knowledge/demo/notas.md", section="## Ausente", ok=False)
        self.add(target="knowledge/demo/notas.md", section="## Configuración", proposal="## Otra sección", ok=False)
        self.add(target="knowledge/demo/notas.md", section="## Configuración", proposal="Modo corregido.")
        approval, diff = self.approval("--id", "camara")
        self.assertIn("-Modo anterior.", diff)
        self.assertIn("+Modo corregido.", diff)
        self.assertEqual(path.read_text(), before)
        path.write_text(before + "\nInformación posterior.\n")
        result = self.cli("pending", "consolidate", "--id", "camara", "--approve", approval, ok=False)
        self.assertIn("ha cambiado", result.stderr)
        path.write_text(before)
        self.cli("pending", "consolidate", "--id", "camara", "--approve", approval)
        result = path.read_text()
        self.assertIn("~~~md\n## Configuración\n~~~", result)
        self.assertIn("## Configuración\n\nModo corregido.\n\n## Validación\n\nPrueba conservada.", result)
        self.assertNotIn("Ajustes antiguos.", result)
        self.assertIn("ya está", self.cli("pending", "consolidate", "--project", "demo", "--dry-run").stdout)
        self.stage_valid_repo()
        self.git("commit", "-qm", "Corrección editorial verificada")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.cli("pending", "published", "--id", "camara", "--confirm")

    def test_section_replacement_preserves_accepted_adr(self):
        self.register()
        path = self.document("projects/demo/decisions/camara.md", "project.demo.adr.camara",
                             type="adr", decision_status="accepted", body="## Decisión\n\nCámara fija.")
        before = path.read_text()
        self.add(target="projects/demo/decisions/camara.md", section="## Decisión", proposal="Cámara móvil.")
        result = self.cli("pending", "consolidate", "--project", "demo", "--dry-run", ok=False)
        self.assertIn("ADR ya se ha resuelto", result.stderr)
        self.assertEqual(path.read_text(), before)

    def test_pending_cleanup_verifies_publication_or_requires_explicit_discard(self):
        self.register()
        self.add()
        self.add(candidate="otra", target="knowledge/demo/perspectiva.md", proposal="Limitar la perspectiva.")
        candidates = self.repo / ".pending"
        approval, _ = self.approval("--id", "camara")
        self.cli("pending", "consolidate", "--id", "camara", "--approve", approval)
        self.stage_valid_repo()
        self.git("commit", "-qm", "Publicación sintética")
        self.cli("pending", "published", "--id", "camara", "--ref", "HEAD", "--confirm", ok=False)
        self.assertTrue((candidates / "camara.yaml").exists())
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertIn("camara", self.cli("pending", "published", "--id", "camara").stdout)
        self.assertTrue((candidates / "camara.yaml").exists())
        result = self.cli("pending", "published", "--id", "camara", "--id", "otra", "--confirm", ok=False)
        self.assertIn("no acredita la publicación de otra", result.stderr)
        self.assertTrue((candidates / "camara.yaml").exists())
        self.cli("pending", "published", "--id", "camara", "--confirm")
        self.assertFalse((candidates / "camara.yaml").exists())
        self.assertTrue((candidates / "otra.yaml").exists())
        self.cli("pending", "discard", "--confirm", ok=False)
        self.assertIn("otra", self.cli("pending", "discard", "--id", "otra").stdout)
        self.assertTrue((candidates / "otra.yaml").exists())
        self.cli("pending", "discard", "--id", "otra", "--confirm")
        self.assertFalse((candidates / "otra.yaml").exists())

    def test_detects_representative_secrets_without_printing_values(self):
        self.register()
        values = (
            "AK" + "IA" + "X" * 16,
            "gh" + "p_" + "X" * 36,
            "-----BEGIN " + "PRIVATE KEY-----",
            "sk" + "-proj-" + "X" * 24,
            "pass" + "word = " + "sintetico-1234",
        )
        for value in values:
            with self.subTest(value_type=len(value)):
                self.document(body=value)
                result = self.cli("validate", ok=False)
                self.assertIn("secreto", result.stderr)
                self.assertNotIn(value, result.stderr)
                result = self.add(proposal=value, ok=False)
                self.assertNotIn(value, result.stderr)
        self.assertFalse((self.repo / ".pending").exists())

    def test_staged_partial_and_unstaged_index_changes(self):
        self.register()
        path = self.document("knowledge/demo/nota con espacios.md")
        self.stage_valid_repo()
        index_before = (self.repo / ".git/index").read_bytes()
        good = path.read_text()
        path.write_text(good.replace("status: active", "status: inválido"))
        (self.repo / "INDEX.md").write_text("# Cambio sin preparar\n")
        self.cli("validate", ok=False)
        self.cli("validate", "--staged")
        self.assertEqual((self.repo / ".git/index").read_bytes(), index_before)
        self.git("add", path.name, cwd=path.parent)
        path.write_text(good)
        self.assertIn("Estado", self.cli("validate", "--staged", ok=False).stderr)

    def test_staged_detects_renames_deletions_duplicates_and_intent_to_add(self):
        self.register()
        self.document("knowledge/demo/nota inicial.md")
        self.stage_valid_repo()
        self.git("commit", "-qm", "Base sintética")
        self.write("knowledge/demo/pendiente.md", "Sin metadatos")
        self.git("add", "-N", "knowledge/demo/pendiente.md")
        self.cli("validate", "--staged")
        (self.repo / "knowledge/demo/pendiente.md").unlink()
        self.git("mv", "knowledge/demo/nota inicial.md", "knowledge/demo/nota final.md")
        self.assertIn("INDEX.md", self.cli("validate", "--staged", ok=False).stderr)
        self.stage_valid_repo()
        self.cli("validate", "--staged")
        self.document("knowledge/demo/duplicado.md")
        self.git("add", "knowledge/demo/duplicado.md")
        self.assertIn("duplicado", self.cli("validate", "--staged", ok=False).stderr)
        self.git("rm", "-f", "knowledge/demo/duplicado.md")
        self.git("rm", "-f", "knowledge/demo/nota final.md")
        self.cli("validate", "--staged", ok=False)
        self.stage_valid_repo()
        self.cli("validate", "--staged")

    def test_staged_rejects_local_files_and_symlinks(self):
        self.write(".pending/nota.yaml", "dato: sintético")
        self.git("add", "-f", ".pending/nota.yaml")
        self.assertIn("exclusivamente local", self.cli("validate", "--staged", ok=False).stderr)
        self.git("rm", "--cached", ".pending/nota.yaml")
        (self.repo / "enlace.md").symlink_to(self.temp / "fuera")
        self.stage_valid_repo()
        self.assertIn("enlace simbólico", self.cli("validate", "--staged", ok=False).stderr)

    def test_setup_preserves_custom_hook_configuration(self):
        self.git("config", "--local", "core.hooksPath", "hooks-personalizados")
        result = self.execute("./scripts/setup.sh", ok=False)
        self.assertIn("personalizado", result.stderr)
        self.assertEqual(self.git("config", "--local", "--get", "core.hooksPath").stdout.strip(), "hooks-personalizados")
        self.assertFalse((self.repo / ".venv").exists())

    def test_hook_allows_valid_commits_and_blocks_invalid_staging(self):
        self.register()
        path = self.document()
        self.git("config", "--local", "core.hooksPath", ".githooks")
        self.stage_valid_repo()
        good = path.read_text()
        path.write_text(good.replace("status: active", "status: inválido"))
        first = self.git("commit", "-qm", "Versión válida preparada")
        self.assertIn("Validación correcta", first.stdout + first.stderr)
        previous = self.git("rev-parse", "HEAD").stdout
        self.git("add", "knowledge/demo/notas.md")
        path.write_text(good)
        result = self.git("commit", "-qm", "Versión inválida preparada", ok=False)
        self.assertIn("Estado de ciclo", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout, previous)


if __name__ == "__main__":
    unittest.main()
