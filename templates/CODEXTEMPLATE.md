# Contexto de KnowledgeBase para Codex

Ruta local: `[RUTA_DE_KNOWLEDGEBASE]`. Si ya se conoce, ID autorizado del proyecto: `[PROJECT_ID]`.

- Consulta la base solo cuando el usuario lo pida o falte contexto técnico relevante. No hagas lecturas al iniciar una sesión ni por cada mensaje.
- Desde el checkout activo, usa el comando selectivo que necesites. La CLI local resuelve el ámbito en la misma llamada. Si ya conoces el ID, reutilízalo con `--project` mientras trabajes en el mismo repositorio. La CLI vuelve a comprobar el registro vigente.
- Si cambias de repositorio o falla la identificación, vuelve a resolver el ámbito. Ante ambigüedad, confirma el ID autorizado con el usuario. No registres proyectos automáticamente ni uses una consulta global como alternativa.
- Aplica los límites de recuperación y reutiliza el contexto obtenido. Prepara candidatos locales tras hitos significativos, resume las tareas al cerrarlas y solicita autorización para consolidar, archivar o publicar el lote revisado.
- Excluye proyectos corporativos y datos personales, financieros o ajenos al código autorizado.

Consulta `integrations/codex.md` de KnowledgeBase cuando necesites este flujo.
