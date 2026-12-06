import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'
import type { ProjectModule, ProjectRecord } from '../api/types'
import { Empty, ErrorBox, Loading } from '../components/common'

export default function ProjectMapPage() {
  const { projectId = '' } = useParams()
  const [selectedId, setSelectedId] = useState('')
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const project = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => api.project(projectId),
    refetchInterval: (query) => query.state.data?.indexing ? 1000 : false,
  })
  const map = useQuery({
    queryKey: ['project-map', projectId],
    queryFn: () => api.projectMap(projectId),
    enabled: project.data?.status === 'ready' && !project.data.indexing,
  })
  const reindex = useMutation({
    mutationFn: () => api.reindexProject(projectId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['project', projectId] })
      await queryClient.invalidateQueries({ queryKey: ['projects'] })
    },
  })
  const remove = useMutation({
    mutationFn: () => api.deleteProject(projectId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['projects'] })
      navigate('/projects')
    },
  })

  useEffect(() => {
    const modules = map.data?.modules ?? []
    if (modules.length && !modules.some((item) => item.id === selectedId)) setSelectedId(modules[0].id)
  }, [map.data, selectedId])

  const selected: ProjectModule | undefined = map.data?.modules.find((item) => item.id === selectedId)
  if (project.isLoading) return <Loading what="Loading project" />
  if (project.isError) return <div className="page"><ErrorBox error={project.error} /></div>
  const record = project.data
  if (!record) return null

  function deleteProject(record: ProjectRecord) {
    if (window.confirm(`Delete the local index for "${record.name}"? Your project files will not be changed.`)) remove.mutate()
  }

  return (
    <div className="page project-map-page">
      <header className="page-heading row">
        <div>
          <p><Link to="/projects">Projects</Link> / {record.name}</p>
          <h1>Module map</h1>
          <code className="path" title={record.path}>{record.path}</code>
        </div>
        <span className="spacer" />
        <Link className="button primary" to={`/projects/${encodeURIComponent(projectId)}/chat`}>Chat with project</Link>
        <button type="button" disabled={record.indexing || reindex.isPending} onClick={() => reindex.mutate()}>Reindex</button>
        <button type="button" className="danger" onClick={() => deleteProject(record)}>Delete index</button>
      </header>

      {record.indexing && (
        <p className="state" role="status">
          Indexing: {String(record.progress?.phase ?? record.status)}
          {record.progress?.files_total ? ` · ${String(record.progress.files_done ?? 0)} / ${String(record.progress.files_total)} files` : ''}
        </p>
      )}
      {record.error && <ErrorBox error={record.error} />}
      {reindex.isError && <ErrorBox error={reindex.error} />}
      {remove.isError && <ErrorBox error={remove.error} />}
      {map.isError && <ErrorBox error={map.error} />}
      {map.isLoading && <Loading what="Building module map" />}

      {map.data && (
        <>
          <div className="project-map-summary">
            {map.data.stats.files} files · {map.data.stats.modules} modules · {map.data.stats.edges} dependencies
          </div>
          {map.data.modules.length === 0 ? <Empty>No indexed modules yet.</Empty> : (
            <div className="project-map-layout">
              <nav className="project-module-list" aria-label="Modules">
                {map.data.modules.map((module) => (
                  <button type="button" key={module.id} aria-pressed={selectedId === module.id}
                          className={selectedId === module.id ? 'active' : ''} onClick={() => setSelectedId(module.id)}>
                    <span>{module.id}/</span>
                    <span className="fine">{module.file_count} files</span>
                  </button>
                ))}
              </nav>
              {selected && (
                <section className="project-module-detail" aria-label={`Module ${selected.id}`}>
                  <h2>{selected.id}/</h2>
                  <p className="fine">{selected.kind} · {selected.lines.toLocaleString()} lines · {selected.file_count} files</p>
                  <div className="project-dependencies">
                    <section>
                      <h3>Imports</h3>
                      {selected.imports.length
                        ? selected.imports.map((id) => <button type="button" key={id} onClick={() => setSelectedId(id)}>{id}/</button>)
                        : <span className="fine">No project modules imported.</span>}
                    </section>
                    <section>
                      <h3>Imported by</h3>
                      {selected.imported_by.length
                        ? selected.imported_by.map((id) => <button type="button" key={id} onClick={() => setSelectedId(id)}>{id}/</button>)
                        : <span className="fine">No indexed module depends on this module.</span>}
                    </section>
                    {selected.external.length > 0 && (
                      <section>
                        <h3>External dependencies</h3>
                        <p>{selected.external.join(', ')}</p>
                      </section>
                    )}
                  </div>
                  <h3>Files</h3>
                  <ul className="project-map-files">
                    {selected.files.map((file) => (
                      <li key={file.path}>
                        <code>{file.path}</code>
                        <span className="fine">{file.language} · {file.lines.toLocaleString()} lines · {file.symbols} symbols</span>
                      </li>
                    ))}
                  </ul>
                  {selected.symbols.length > 0 && (
                    <>
                      <h3>Top-level symbols</h3>
                      <ul className="project-map-files">
                        {selected.symbols.map((symbol) => <li key={`${symbol.path}:${symbol.line}:${symbol.name}`}>
                          <code>{symbol.name}</code><span className="fine">{symbol.kind} · {symbol.path}:{symbol.line}</span>
                        </li>)}
                      </ul>
                    </>
                  )}
                </section>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}
