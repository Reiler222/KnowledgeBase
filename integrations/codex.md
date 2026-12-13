# Codex desde VSCode

Abre el proyecto de software en VSCode y usa Codex como de costumbre. Indícale la ruta de KnowledgeBase cuando necesite contexto del proyecto. Puedes localizar el proyecto desde su carpeta:

```bash
python3 /ruta/a/KnowledgeBase/scripts/knowledge.py project resolve --path .
python3 /ruta/a/KnowledgeBase/scripts/knowledge.py search 'consulta concreta' --project PROJECT_ID
```

Si el remoto no identifica un único proyecto habilitado, pide al usuario el ID que corresponda y comprueba que esté autorizado. Prioriza una búsqueda concreta o el ID conocido con `show`. Usa `context` cuando falten datos de conjunto.

Por necesidad de información, cuenta hasta tres documentos de conocimiento, cuatro lecturas administrativas y 6.000 caracteres acumulados. Incluye la configuración, los índices, los encabezados, las fuentes y los avisos en el total de caracteres. La CLI limita cada ejecución. Reutiliza lo recuperado y pide autorización antes de superar cualquier límite. Si navegas por archivos, abre la ficha conocida o el índice del proyecto y usa el índice raíz para descubrir proyectos.

Al cerrar un hito significativo, puedes preparar una propuesta local con `pending add`. Usa `pending review` para revisar fuente y motivo, y `pending consolidate --dry-run` para preparar el diff. Tras la autorización explícita de la huella, aplica el lote y valida. Publica únicamente los pasos Git autorizados, según la [política del proyecto](../README.md).

Usa `todo close` para cerrar y resumir la tarea por ID en la misma sesión. Si hace falta recuperar una tarea extensa, usa `todo review` y sigue el desplazamiento con `--offset` dentro del presupuesto acumulado. Revisa la vista previa de `todo archive --dry-run` y solicita aprobación de la huella antes de aplicarlo.

Si los permisos actuales impiden acceder a KnowledgeBase, explica qué ruta u operación no está disponible. Continúa con el contexto disponible y, si aporta valor, entrega una propuesta Markdown para que el usuario la integre desde KnowledgeBase. El flujo funciona con los mecanismos de permisos habituales de VSCode y Codex.
