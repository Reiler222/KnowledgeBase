# Codex desde VSCode

Abre el proyecto de software en VSCode y usa Codex como de costumbre. Indícale la ruta de KnowledgeBase cuando necesite contexto del proyecto. Puedes localizar el proyecto desde su carpeta:

```bash
python3 /ruta/a/KnowledgeBase/scripts/knowledge.py project resolve --path .
python3 /ruta/a/KnowledgeBase/scripts/knowledge.py search 'consulta concreta' --project PROJECT_ID
```

Si el remoto no identifica un único proyecto habilitado, pide al usuario el ID que corresponda y comprueba que esté autorizado. Para una tarea concreta, prioriza la búsqueda o el ID conocido con `show`. Usa `context` para una orientación inicial cuando falten datos de conjunto. La CLI controla el límite ordinario de documentos y caracteres antes de devolverlos. Reutiliza lo leído en el resto de la sesión.

Al cerrar un hito significativo, puedes preparar una propuesta local con `pending add`. Usa `pending review` para revisar fuente y motivo, y `pending consolidate --dry-run` para preparar el diff. Tras la autorización explícita de la huella, aplica el lote y valida. Publica únicamente los pasos Git autorizados, según la [política del proyecto](../README.md).

Si los permisos actuales impiden acceder a KnowledgeBase, explica qué ruta u operación no está disponible. Continúa con el contexto disponible y, si aporta valor, entrega una propuesta Markdown para que el usuario la integre desde KnowledgeBase. El flujo funciona con los mecanismos de permisos habituales de VSCode y Codex.
