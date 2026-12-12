# Codex desde VSCode

Abre el proyecto de software en VSCode y usa Codex como de costumbre. Indícale la ruta de KnowledgeBase cuando necesite contexto del proyecto. Puedes localizar el proyecto desde su carpeta:

```bash
python3 /ruta/a/KnowledgeBase/scripts/knowledge.py project resolve --path .
python3 /ruta/a/KnowledgeBase/scripts/knowledge.py search 'consulta concreta' --project PROJECT_ID
```

Si el remoto no identifica un único proyecto habilitado, pide al usuario el ID que corresponda y comprueba que esté autorizado. Prioriza una búsqueda concreta o el ID conocido con `show`. Usa `context` cuando falten datos de conjunto.

Cuenta hasta tres documentos y 6.000 caracteres en total por necesidad, incluidos índices, encabezados, fuentes y avisos. La CLI limita cada ejecución. Reutiliza lo recuperado y pide autorización antes de ampliar el presupuesto. Si navegas por archivos, abre la ficha conocida o el índice del proyecto y usa el índice raíz para descubrir proyectos.

Al cerrar un hito significativo, puedes preparar una propuesta local con `pending add`. Usa `pending review` para revisar fuente y motivo, y `pending consolidate --dry-run` para preparar el diff. Tras la autorización explícita de la huella, aplica el lote y valida. Publica únicamente los pasos Git autorizados, según la [política del proyecto](../README.md).

Si los permisos actuales impiden acceder a KnowledgeBase, explica qué ruta u operación no está disponible. Continúa con el contexto disponible y, si aporta valor, entrega una propuesta Markdown para que el usuario la integre desde KnowledgeBase. El flujo funciona con los mecanismos de permisos habituales de VSCode y Codex.
