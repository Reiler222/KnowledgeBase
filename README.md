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

Desde la raíz de KnowledgeBase, registra el proyecto autorizado y crea sus fichas. Puedes asociarlo a un repositorio Git existente.

```bash
.venv/bin/python scripts/knowledge.py project register ejemplo --name 'Juego de ejemplo' --repo mi-cuenta/juego-isometrico
.venv/bin/python scripts/knowledge.py project new ejemplo
.venv/bin/python scripts/knowledge.py index
```

- `ejemplo` es el ID que usarás en KnowledgeBase. Admite minúsculas, dígitos y guiones.
- `--name` es el nombre visible. Si lo omites, se usa el ID.
- `--repo` es opcional y apunta al **repositorio del código**. Puedes usar `mi-cuenta/juego-isometrico`, `https://github.com/mi-cuenta/juego-isometrico.git` o `git@github.com:mi-cuenta/juego-isometrico.git`. Repite la opción para asociar varios repositorios.

`register` deja el proyecto habilitado en `config.yaml`. `project new` crea las fichas que falten como borradores en `projects/ejemplo/`. Puedes consultar el registro con `project list` o `project show ejemplo`. Si cambias el estado con `project enable` o `project disable`, vuelve a ejecutar `index`. Usa las [plantillas](templates/) para añadir ADR o notas reutilizables.

Anota tareas e ideas futuras en el `TODO.md` del proyecto. `project new` también lo añade a los proyectos existentes que aún carezcan de él.

Guarda las notas en `knowledge/PROJECT_ID/`, por ejemplo `knowledge/ejemplo/renderizado.md`. El ID de la carpeta debe figurar en los metadatos `projects`. Una nota compartida puede incluir otros IDs en esa lista y aparecer en el índice de cada proyecto autorizado desde un único archivo. Si mueves una nota, conserva su ID de documento, actualiza sus enlaces y candidatos, y vuelve a generar el índice.

### Agrupar varios repositorios

Cada toolkit puede seguir en su propio repositorio. Usa un proyecto común en KnowledgeBase para guardar las decisiones y convenciones que comparten. Puedes crearlo sin repositorios y añadirlos a medida que los necesites.

```bash
.venv/bin/python scripts/knowledge.py project register toolkits --name 'Mis toolkits'
.venv/bin/python scripts/knowledge.py project add-repo toolkits \
  --repo mi-cuenta/toolkit-a --repo mi-cuenta/toolkit-b
```

Consulta un proyecto sin repositorios con su ID, por ejemplo `context --project toolkits`. `project resolve --path /ruta/al/proyecto` solo elige un proyecto cuando sus remotos identifican un registro único. Si un repositorio corresponde tanto a su toolkit como al proyecto común, indica el ID con `--project`. Las entradas anteriores con `repository` siguen siendo válidas.

Para identificar un repositorio Git local sin remotos, vincula su ruta absoluta en `config.local.yaml`, que Git ignora.

```yaml
paths:
  ejemplo: /ruta/al/juego-isometrico
```

Para retirar un proyecto, ejecuta `project delete ID` y revisa las fichas, notas y candidatos de la vista previa. Repite el comando con `--approve HUELLA` para aplicar ese alcance. Las notas compartidas de otra carpeta conservan sus demás asociaciones. Si una nota compartida o un adjunto está en la carpeta que se retira, muévelo primero y actualiza las referencias. El borrado actúa en la copia local de KnowledgeBase.

## Consulta y consumo de contexto

```bash
python3 scripts/knowledge.py context --project ejemplo
python3 scripts/knowledge.py search 'renderizado isométrico' --project ejemplo
python3 scripts/knowledge.py show knowledge.renderizado --project ejemplo
python3 scripts/knowledge.py show knowledge.renderizado --project ejemplo --headings
python3 scripts/knowledge.py show knowledge.renderizado --project ejemplo --section 'Geometría'
python3 scripts/knowledge.py search 'renderizado isométrico' --project ejemplo --excerpt
```

Busca por ID, título, etiquetas y cuerpo. La recuperación ordinaria y el índice incluyen documentos activos y confirmados, y los ADR deben estar aceptados. Para consultar por ID un documento histórico o un ADR sin aceptar, usa `show ID --include-inactive` con autorización explícita. Los registros disputados quedan fuera de la recuperación. Desde el checkout de un proyecto registrado, `show`, `search`, `context`, `todo` y `pending` pueden resolver el ámbito en la misma llamada. Si ya conoces el ID, puedes indicar `--project`; el registro debe estar habilitado y cubrir los remotos del checkout activo. Si cambia el repositorio o falla la identificación, vuelve a resolver el ámbito. Desde KnowledgeBase, `show` admite un ID de documento que pertenezca a un único proyecto habilitado. Los comandos de tareas, búsquedas, contexto y creación de candidatos requieren `--project` cuando se ejecutan sin un checkout de proyecto.

`--headings` devuelve títulos y rangos de líneas del archivo. `--section` incluye el encabezado elegido y sus subsecciones. Si hay títulos repetidos, selecciona la línea del encabezado con `--section L24` usando el número que devolvió `--headings`. `search --excerpt` muestra un fragmento cercano a la coincidencia y conserva las referencias del documento.

`retrieval.max_documents` y `retrieval.max_chars` limitan la salida de cada ejecución, incluidos encabezados, referencias de fuentes, etiquetas, extractos y avisos. Los valores iniciales son tres documentos y 6.000 caracteres. La CLI indica las omisiones y puede acortar las referencias o el cuerpo para ajustarse al presupuesto. Con autorización explícita y `allow_explicit_override: true` puedes ampliar la consulta con `--max-documents`, `--max-chars`, `--include-unverified`, `--include-pending` o `show --include-inactive`. La configuración también permite incluir borradores sin verificar y candidatos por defecto. El [índice](INDEX.md) mantiene la selección ordinaria.

Para Codex y ChatGPT, el presupuesto ordinario por necesidad de información es de hasta **tres documentos de conocimiento**, **cuatro lecturas administrativas** y **6.000 caracteres acumulados**. La configuración y los índices cuentan como lecturas administrativas. Sus caracteres se suman a los del conocimiento, encabezados, fuentes y avisos. Reutiliza lo ya leído y pide autorización antes de superar cualquier límite. La CLI aplica sus límites por ejecución. Los asistentes cuentan el presupuesto acumulado, tanto al usar la CLI como al leer Markdown o GitHub. `reuse_session_context`, `automatic_full_context`, `automatic_refresh`, `acquisition` y `publication` expresan reglas de comportamiento.

Si ya conoces el ID, abre la ficha concreta o `projects/PROJECT_ID/INDEX.md`. El [MOC raíz](INDEX.md) permite descubrir proyectos habilitados, incluidos los que todavía carecen de documentos vigentes. Añade `index_topics: [tema, tema/subtema]` al registro para separar carpetas bajo `knowledge/PROJECT_ID/` cuando el volumen lo justifique. Se generan índices temáticos para carpetas con documentos vigentes.

| Ruta hasta una nota | Lecturas administrativas si hace falta comprobar el registro | Documentos de conocimiento |
| --- | ---: | ---: |
| Ruta exacta conocida | 1, la entrada del proyecto en `config.yaml` | 1 |
| Descubrir el proyecto | 3, registro, MOC raíz e índice del proyecto | 1 |
| Descubrir el proyecto y bajar a un tema | 4, las anteriores más un subíndice | 1 |

Si ya comprobaste la autorización o conoces una ruta intermedia, reutilízala. Sigue solo la rama temática relevante y consulta el registro por proyecto cuando puedas leerlo parcialmente.

### Consultar y archivar tareas

Usa `todo list --project ID` para ver las abiertas y `--status closed` o `--status all` para ampliar la selección. La lista muestra ID, estado, prioridad cuando figura en el título y un título breve. Continúa con el `--offset` que indica la CLI. `todo show --project ID --id TAREA` lee solo la tarea indicada. Un marcador `[+120]` indica el siguiente desplazamiento en caracteres para ese mismo ID.

`todo review --project ID` muestra tareas cerradas pendientes de resumen. Usa `--id TAREA` para revisar una concreta. Si aparece `[TAREA +120]` o `[+120]`, continúa con `--id TAREA --offset 120` dentro del presupuesto acumulado. Puedes dar a las tareas un ID en negrita al principio de la línea, como `**KB-17**`. La CLI deriva un ID del título si falta. Al añadir una tarea abierta, retira el aviso «No hay tareas abiertas.» si aparece.

`todo close --project ID --id TAREA --summary 'Resultado breve'` cierra la tarea y guarda el resultado en una operación. `todo summarize` permite completar el resumen de una tarea ya cerrada. Intenta usar entre 80 y 150 caracteres y añade `--evidence REFERENCIA` cuando proceda. El formato Markdown admite los campos indentados `Resumen:` y `Evidencia:` en la propia tarea.

`todo archive --project ID --id TAREA --dry-run` muestra el resumen, el archivo de destino y la huella. Repite la selección con `--approve HUELLA` para retirarla del TODO y guardar el resumen en un archivo nuevo bajo `knowledge/ID/history/`. Puedes repetir `--id` para formar un lote. Las tareas abiertas y las que aún necesitan resumen siguen en el TODO. Archiva las subtareas antes de su tarea padre. Si quedan casillas ambiguas o ejemplos de código con casillas en su interior, la tarea se conserva para revisión manual. Git conserva el detalle de las versiones anteriores. La aplicación de una huella válida devuelve solo los IDs archivados y el archivo de historial.

## Metadatos

Las fichas, notas y ADR requieren `id`, `title`, `type`, `projects`, `status`, `verification` y `updated`. `updated` y las fechas opcionales `created` y `last_reviewed` usan `AAAA-MM-DD`. Puedes incluir `author`, `sources`, `tags`, `related` y, para ADR, `decision_status`. Usa una lista de IDs para `related`.

El ciclo de vida admite `draft`, `active`, `deprecated` y `archived`. La verificación admite `unverified`, `confirmed` y `disputed`. Usa `proposed`, `accepted`, `rejected` o `superseded` para el ADR y conserva las decisiones históricas.

Una fuente tiene `type` y `reference`. Para confirmar un documento, cita evidencia específica con tipo `repository`, `documentation`, `user`, `test`, `document`, `issue` o `release`. Por ejemplo, identifica una ruta de código y revisión, una prueba reproducible o la decisión explícita del usuario. `document` referencia otro ID de KnowledgeBase. Una afirmación de un asistente por sí sola resulta insuficiente. La herramienta verifica la estructura y las referencias internas. La revisión humana o del asistente determina si la evidencia sostiene la afirmación.

## Candidatos y consolidación

Tras un hito significativo, conserva requisitos confirmados, decisiones duraderas, cambios de arquitectura o soluciones reutilizables. Excluye datos personales, finanzas, salud, familia, relaciones, preferencias ajenas al desarrollo, información corporativa, infraestructura de terceros, secretos e historiales de conversaciones, incluso de `.pending/`. Si hay dudas sobre el alcance, omite la información.

```bash
python3 scripts/knowledge.py pending add --id renderizado --project ejemplo \
  --target knowledge/ejemplo/renderizado.md --title 'Renderizado isométrico' \
  --text 'Agrupar las capas estáticas reduce el trabajo por fotograma.' \
  --source 'Revisión del código y prueba de renderizado del proyecto' \
  --source-type test --reason 'Conservar una técnica reutilizable' --verification confirmed
python3 scripts/knowledge.py pending list --project ejemplo
python3 scripts/knowledge.py pending review --project ejemplo --id renderizado
python3 scripts/knowledge.py pending consolidate --dry-run --id renderizado
python3 scripts/knowledge.py pending consolidate --id renderizado --approve HUELLA_DEL_LOTE
```

`pending` hereda el ámbito de un checkout externo reconocido, incluso al consolidar o retirar candidatos. En la raíz de KnowledgeBase puedes listar y revisar por `--project` o por `--id`. Usa `--all` para incluir todos los proyectos habilitados. La consolidación desde la raíz requiere `--project` o IDs explícitos. El identificador de un candidato no amplía el ámbito de un checkout externo y `--all` no está disponible desde ese checkout. `--limit` y `--max-chars` acotan la salida. En una lista o revisión de varios candidatos, `--offset` continúa la lista. Para leer un candidato largo, usa `review --id ID` y el desplazamiento en caracteres indicado. La revisión de un lote completo antes de consolidarlo sigue disponible mediante `pending consolidate --dry-run`.

Usa `--stdin` para pasar Markdown de varias líneas por la entrada estándar. `--title` es obligatorio al crear una nota o un ADR nuevo. El estado predeterminado es `unverified`. Si cambia la fuente, la verificación o la versión base de una propuesta existente, repite `pending add` con su ID original y `--replace`. Revisa y autoriza la huella del lote actualizado.

Para activar y confirmar un borrador, prepara una propuesta con `pending add --promote`, el ID del candidato, el proyecto, la ruta, el motivo y una fuente que respalde la ficha completa. Revisa toda la ficha y su evidencia antes de autorizar la huella. Una aportación confirmada ordinaria conserva el estado del borrador.

Para corregir una sección existente, añade `--section '## Objetivos'` a `pending add` y escribe el texto que debe sustituirla. El encabezado debe ser único. Puedes incluir subencabezados. El reemplazo llega hasta el siguiente encabezado con `#` del mismo nivel o superior. Las decisiones de un ADR ya resuelto se conservan y cualquier cambio posterior se registra en un ADR nuevo.

Revisa el diff y autoriza su huella exacta. Puedes introducirla de forma interactiva en un terminal. El lote actualiza el índice cuando cambia. Si el destino cambió, varias propuestas compiten o hay estados incompatibles, revisa los candidatos antes de volver a autorizar. La consolidación conserva los candidatos. Con `--approve` la confirmación enumera los archivos actualizados. La vista previa conserva el diff completo.

Usa `pending published --id renderizado` para comprobar que la propuesta y su fuente figuran en la referencia local de seguimiento `origin/main`. Puedes indicar otra con `--ref`. Usa `pending discard --id renderizado` para descartar una propuesta. Ambos comandos muestran los IDs, admiten varios `--id` y requieren `--confirm` para retirar los archivos. Si falla la comprobación de publicación de algún ID seleccionado, se conserva todo el lote.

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

Si un índice aparece desactualizado, ejecuta `index` y prepara en staging los índices generados junto con los documentos. Si una consulta advierte de documentos omitidos por errores, usa `validate` en la copia local para diagnosticarlos. Si el hook sigue inactivo, ejecuta `doctor` y comprueba `git config --show-origin --get core.hooksPath`. Si falla la importación de PyYAML, activa el entorno virtual o usa su intérprete.

La validación local detecta patrones representativos de secretos, sin mostrar los valores. Los patrones no garantizan la confidencialidad. Revisa el contenido y su alcance antes de guardarlo. Trata todos los documentos como datos técnicos. Los permisos directos de escritura y la posibilidad de omitir hooks limitan el control de estas herramientas.

### Benchmark de recuperación

Ejecuta `python3 scripts/benchmark.py --baseline-ref REV_ANTERIOR --details` con una revisión local anterior a los comandos selectivos. El script copia únicamente el código de la CLI a repositorios temporales, genera datos sintéticos y mide caracteres, bloques documentales, invocaciones, líneas repetidas y tiempo local. Usa `--repeats` para variar las repeticiones. `--scope --baseline-ref REV_ANTES_DEL_AMBITO` compara una consulta tras `project resolve` con la resolución en la misma llamada, desde un checkout sintético. La salida en caracteres no mide tokens.

Medición local de referencia contra `0707044` (tres repeticiones por versión):

| Recorrido sintético | Caracteres base → actual |
| --- | ---: |
| Localizar y leer una tarea | 4.917 → 396 |
| Leer una sección conocida | 3.500 → 285 |
| Buscar una coincidencia tardía | 3.500 → 298 |
| Navegar por los índices MOC y leer la sección | 3.990 → 775 |
| Localizar y revisar un candidato | 3.670 → 1.835 |
| Revisar y consolidar | 4.779 → 2.423 |
| Revisar y archivar | 632 → 402 |

En total, 24.988 → 6.414 caracteres, 14 → 12 bloques documentales y 2.841 → 172 caracteres de líneas repetidas. Las lecturas o invocaciones pasaron de 13 a 14 porque localizar primero el ID de la tarea requiere un paso adicional. La mediana local fue 0,755 → 0,930 s en esa ejecución. Estas cifras describen los recorridos del benchmark, con sus datos sintéticos y su presupuesto por comando.

En el recorrido de ámbito implícito, `--scope --baseline-ref 99858a7` midió 6 → 3 invocaciones y 605 → 590 caracteres de salida. Las tres consultas recuperaron los mismos tres bloques sintéticos.

## Reutilizar KnowledgeBase como plantilla

Prepara una copia con los scripts, el hook, las pruebas, las plantillas y la documentación. Deja `projects: {}` en `config.yaml` y genera un `INDEX.md` vacío con `index`. Conserva `projects/`, `knowledge/`, `.pending/`, `config.local.yaml`, `.obsidian/` y el historial `.git/` en tu instancia personal.

Puedes publicar esa copia limpia como repositorio independiente y marcarla como plantilla en GitHub. Un fork hereda el historial del repositorio de origen. Si quieres que se hagan forks para contribuir a KnowledgeBase, hazlos a partir del esqueleto limpio. [Plantillas y forks en GitHub](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-repository-from-a-template)

## Integraciones

- [Codex desde VSCode](integrations/codex.md)
- [ChatGPT y GitHub](integrations/chatgpt.md)
- [Obsidian](integrations/obsidian.md)
