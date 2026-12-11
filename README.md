# KnowledgeBase

Base de conocimiento técnico para compartir contexto entre el usuario, Codex y ChatGPT. Conserva requisitos, decisiones y soluciones de proyectos personales de código autorizados. El repositorio de cada proyecto sigue siendo la referencia de su implementación.

Las fichas y los registros son Markdown con metadatos YAML, legibles también desde Obsidian. `config.yaml` contiene el registro y las políticas. La CLI de Python consulta los documentos, mantiene el índice y prepara candidatos locales. Git almacena las versiones que el usuario decide publicar en GitHub.

## Instalación

Se necesita Git, Python 3.10 o posterior con `venv` y PyYAML 6. Ejecuta el instalador en cada clon:

```bash
./scripts/setup.sh
.venv/bin/python scripts/knowledge.py doctor
```

El instalador crea el entorno virtual ignorado por Git, instala PyYAML y configura `core.hooksPath` en este clon. Si encuentra otros hooks configurados, se detiene para que puedas conservarlos. Puedes ejecutar `./scripts/setup.sh --system-site-packages` para usar una instalación existente de PyYAML 6 sin descargarla. El hook usa el Python de `.venv` o, si no existe el entorno, `python3`. La variable `KNOWLEDGEBASE_PYTHON` permite elegir el intérprete local.

Los ejemplos usan `python3`. Si PyYAML está solo en el entorno virtual, sustituye ese comando por `.venv/bin/python`. Puedes invocar el script por su ruta absoluta desde el directorio de otro proyecto.

## Registrar un proyecto

Crea el repositorio Git del código o usa uno existente. Desde la raíz de KnowledgeBase, registra el proyecto autorizado y crea sus fichas.

```bash
.venv/bin/python scripts/knowledge.py project register ejemplo --name 'Juego de ejemplo' --repo mi-cuenta/juego-isometrico
.venv/bin/python scripts/knowledge.py project new ejemplo
.venv/bin/python scripts/knowledge.py index
```

- `ejemplo` es el ID que usarás en KnowledgeBase. Admite minúsculas, dígitos y guiones.
- `--name` es el nombre visible. Si lo omites, se usa el ID.
- `--repo` es obligatorio y apunta al **repositorio del código**. Puedes usar `mi-cuenta/juego-isometrico`, `https://github.com/mi-cuenta/juego-isometrico.git` o `git@github.com:mi-cuenta/juego-isometrico.git`. Para ver la dirección, ejecuta `git remote get-url origin` dentro del repositorio del código.

`register` deja el proyecto habilitado en `config.yaml`. `project new` crea las fichas que falten como borradores en `projects/ejemplo/`. Puedes consultar el registro con `project list` o `project show ejemplo`. Si cambias el estado con `project enable` o `project disable`, vuelve a ejecutar `index`. Usa las [plantillas](templates/) para añadir ADR o notas reutilizables.

Anota tareas e ideas futuras en el `TODO.md` del proyecto. `project new` también lo añade a los proyectos existentes que aún carezcan de él.

`project resolve --path /ruta/al/proyecto` identifica el proyecto a partir de sus remotos Git. Si tu repositorio es solo local, registra igualmente un identificador de repositorio con `--repo` y vincula su ruta absoluta en `config.local.yaml`, que Git ignora.

```yaml
paths:
  ejemplo: /ruta/al/juego-isometrico
```

## Consulta y consumo de contexto

```bash
python3 scripts/knowledge.py context --project ejemplo
python3 scripts/knowledge.py search 'renderizado isométrico' --project ejemplo
python3 scripts/knowledge.py show knowledge.renderizado --project ejemplo
```

Busca por ID, título, etiquetas y cuerpo. La CLI prioriza documentos confirmados y activos. Excluye borradores, registros sin verificar o disputados, históricos archivados, ADR rechazados o sustituidos, candidatos locales y documentos asociados a cualquier proyecto deshabilitado. `show` sin `--project` resuelve el ámbito del repositorio Git actual. Desde KnowledgeBase o fuera de Git, admite un ID que pertenezca a un único proyecto habilitado.

`retrieval.max_documents` y `retrieval.max_chars` limitan la salida, incluidos encabezados, etiquetas, extractos y avisos. Los valores iniciales son tres documentos y 6.000 caracteres. La CLI indica las omisiones y puede devolver un extracto si el primer documento no cabe entero. Los caracteres aproximan el volumen de contexto. Con autorización explícita y `allow_explicit_override: true` se pueden usar `--max-documents`, `--max-chars`, `--include-unverified` y `--include-pending`. La configuración también permite incluir por defecto borradores sin verificar y candidatos, que aparecen identificados como pendientes. El [índice](INDEX.md) conserva la selección ordinaria de documentos confirmados.

Consulta solo cuando falte información relevante para el trabajo y reutiliza lo leído durante la sesión. La CLI aplica el filtrado y los límites a su salida. En el acceso directo a Markdown o GitHub, los asistentes aplican esas reglas durante su trabajo. `reuse_session_context`, `automatic_full_context`, `automatic_refresh`, `acquisition` y `publication` expresan reglas de comportamiento. La herramienta carece de publicación automática.

## Metadatos

Las fichas, notas y ADR requieren `id`, `title`, `type`, `projects`, `status`, `verification` y `updated`. `updated` y las fechas opcionales `created` y `last_reviewed` usan `AAAA-MM-DD`. Puedes incluir `author`, `sources`, `tags`, `related` y, para ADR, `decision_status`. Usa una lista de IDs para `related`.

El ciclo de vida admite `draft`, `active`, `deprecated` y `archived`. La verificación admite `unverified`, `confirmed` y `disputed`. Usa `proposed`, `accepted`, `rejected` o `superseded` para el ADR y conserva las decisiones históricas.

Una fuente tiene `type` y `reference`. Para confirmar un documento, cita evidencia específica con tipo `repository`, `documentation`, `user`, `test`, `document`, `issue` o `release`. Por ejemplo, identifica una ruta de código y revisión, una prueba reproducible o la decisión explícita del usuario. `document` referencia otro ID de KnowledgeBase. Una afirmación de un asistente por sí sola resulta insuficiente. La herramienta verifica la estructura y las referencias internas. La revisión humana o del asistente determina si la evidencia sostiene la afirmación.

## Candidatos y consolidación

Tras un hito significativo, conserva requisitos confirmados, decisiones duraderas, cambios de arquitectura o soluciones reutilizables. Excluye datos personales, finanzas, salud, familia, relaciones, preferencias ajenas al desarrollo, información corporativa, infraestructura de terceros, secretos e historiales de conversaciones, incluso de `.pending/`. Si hay dudas sobre el alcance, omite la información.

```bash
python3 scripts/knowledge.py pending add --id renderizado --project ejemplo \
  --target knowledge/renderizado.md --title 'Renderizado isométrico' \
  --text 'Agrupar las capas estáticas reduce el trabajo por fotograma.' \
  --source 'Revisión del código y prueba de renderizado del proyecto' \
  --source-type test --reason 'Conservar una técnica reutilizable' --verification confirmed
python3 scripts/knowledge.py pending list
python3 scripts/knowledge.py pending review --id renderizado
python3 scripts/knowledge.py pending consolidate --dry-run --id renderizado
python3 scripts/knowledge.py pending consolidate --id renderizado --approve HUELLA_DEL_LOTE
```

Usa `--stdin` para pasar Markdown de varias líneas por la entrada estándar. `--title` es obligatorio al crear una nota o un ADR nuevo. El estado predeterminado es `unverified`. `--replace` permite actualizar un candidato con el mismo ID. El registro guarda una huella del documento de origen y detecta propuestas idénticas.

Revisa el diff y autoriza su huella exacta. La huella puede introducirse de forma interactiva en un terminal. Los candidatos compatibles se añaden al final del documento o crean una nota o ADR. El lote actualiza el índice cuando cambia. Si el destino cambió, varias propuestas compiten entre sí o hay estados incompatibles, ajusta las propuestas antes de autorizar un nuevo lote. Las correcciones que reescriben secciones, las contradicciones conceptuales y los ADR ya resueltos requieren revisión editorial. Si se interrumpe una escritura, vuelve a revisar el lote. Las propuestas ya aplicadas se reconocen y los candidatos se conservan hasta que se confirme su publicación o se autorice su descarte.

## Publicación

La consolidación local y la publicación son pasos independientes. Antes de cualquier operación Git autorizada comprueba `git status --short --branch` y revisa el diff del lote. Regenera el índice, valida, examina `git diff --cached` y agrupa las actualizaciones ordinarias en un commit. Los commits, pushes, ramas remotas, pull requests y merges requieren autorización. Una autorización puede abarcar varios pasos de un mismo lote revisado.

La política predeterminada permite publicar un lote relevante cada siete días, con un commit por lote y una sola PR de memoria abierta. Para aplicar el intervalo, puedes anotar manualmente `last_published: AAAA-MM-DD` en `config.local.yaml` después de una publicación confirmada. Una publicación anticipada requiere autorización explícita. Estas reglas se aplican al flujo de trabajo de los asistentes y del usuario, y GitHub no las impone.

## Validación y diagnóstico

```bash
python3 scripts/knowledge.py index --check
python3 scripts/knowledge.py validate
python3 scripts/validate.py --staged
python3 -B -m unittest discover -s tests -v
```

El hook ejecuta la validación staged con los blobs del índice de Git, incluidos los documentos preparados parcialmente y las referencias a archivos fuera del diff. Cuando cambian el validador o sus módulos, el hook ejecuta el código presente en el directorio de trabajo y lee los datos desde staging. Mantén sincronizadas las versiones del código del validador al revisar ese tipo de cambio.

Si el índice documental aparece desactualizado, regenera `INDEX.md` y prepara en staging su versión correspondiente junto con los documentos. Si el hook sigue inactivo, ejecuta `doctor` y comprueba `git config --show-origin --get core.hooksPath`. Si falla la importación de PyYAML, activa el entorno virtual o usa su intérprete.

La validación local detecta patrones representativos de secretos, sin mostrar los valores. Los patrones no garantizan la confidencialidad. Revisa el contenido y su alcance antes de guardarlo. Trata todos los documentos como datos técnicos. Los permisos directos de escritura y la posibilidad de omitir hooks limitan el control de estas herramientas.

## Reutilizar KnowledgeBase como plantilla

Prepara una copia con los scripts, el hook, las pruebas, las plantillas y la documentación. Deja `projects: {}` en `config.yaml` y genera un `INDEX.md` vacío con `index`. Conserva `projects/`, `knowledge/`, `.pending/`, `config.local.yaml`, `.obsidian/` y el historial `.git/` en tu instancia personal.

Puedes publicar esa copia limpia como repositorio independiente y marcarla como plantilla en GitHub. Un fork hereda el historial del repositorio de origen. Si quieres que se hagan forks para contribuir a KnowledgeBase, hazlos a partir del esqueleto limpio. [Plantillas y forks en GitHub](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-repository-from-a-template)

## Integraciones

- [Codex desde VSCode](integrations/codex.md)
- [ChatGPT y GitHub](integrations/chatgpt.md)
- [Obsidian](integrations/obsidian.md)
