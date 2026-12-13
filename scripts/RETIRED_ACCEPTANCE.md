# Historical acceptance scripts

The legacy v0.7 workflow, v0.9 project links, v1.0 independent RAG and standalone knowledge
acceptance scripts predate the retirement of those pages. Use their matching historical
release in a disposable environment, not the current API or a production deployment:
`verify_v07.py`, `verify_v07_restart.py`, `verify_v09.py`, `verify_v10_tcp.py`,
`verify_v10_browser.mjs`, `evaluate_v10_automatic.py` and `evaluate_knowledge.py`.

The current app does not mount the retired endpoints. Shared storage and archive regression
coverage use synthetic fixtures; existing records, database schemas and export formats
remain intact.
