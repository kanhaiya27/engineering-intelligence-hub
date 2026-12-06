"""
Project mode: a local, private code copilot for the user's own project.

Application only, never used by Systems A-E. Everything runs on this machine (Ollama, BGE,
a local Qdrant); nothing is sent anywhere. Indexing only READS the user's project: the
registry, indexes and backups live under ``app.projects.data_dir`` (git-ignored).

Modules:
  config    settings (``app.projects`` in configs/inference.yaml)
  scanner   which files of a project are indexed (.gitignore + default skips)
  symbols   definitions, calls and imports per file (Python AST; tree-sitter / regex otherwise)
  store     per-project SQLite: files (mtime + hash), symbols, references
  modules   module map: folders/packages, their files and symbols, import edges
  vectors   one Qdrant collection per project, ``eih_project_<id>``
  indexer   full and incremental indexing
  registry  the list of opened projects
  watcher   re-index changed files (watchdog)
  manager   ties it together for the API (background jobs, progress, watchers)
"""
