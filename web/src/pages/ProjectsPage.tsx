import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { ProjectRecord } from '../api/types'
import { Empty, ErrorBox, Loading } from '../components/common'

function IndexProgress({ project }: { project: ProjectRecord }) {
  const progress = project.progress
  if (!project.indexing && project.status !== 'indexing') return null
  const done = Number(progress?.files_done ?? 0)
  const total = Number(progress?.files_total ?? 0)
  const percent = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  return (
    <div className="project-index-progress" role="status">
      <div className="row">
        <strong>{String(progress?.phase ?? project.status)}</strong>
        <span className="spacer" />
        {total > 0 && <span className="fine">{done} / {total} files</span>}
      </div>
      <progress max={100} value={percent} aria-label={`Indexing ${project.name}`} />
      {progress?.error && <p className="state error">{String(progress.error)}</p>}
    </div>
  )
}

function ProjectCard({ project, onReindex, onDelete }: {
  project: ProjectRecord
  onReindex: (id: string) => void
  onDelete: (project: ProjectRecord) => void
}) {
  return (
    <article className="project-card">
      <div className="row project-card-head">
        <div>
          <h3>{project.name}</h3>
          <code className="path" title={project.path}>{project.path}</code>
        </div>
        <span className={`badge ${project.status === 'ready' ? 'status-approved' : project.status === 'error' ? 'status-rejected' : 'status-pending'}`}>
          {project.indexing ? 'indexing' : project.status}
        </span>
      </div>
      <IndexProgress project={project} />
      {project.error && <p className="state error" role="alert">{project.error}</p>}
      <p className="fine project-counts">
        {project.files} files · {project.modules} modules · {project.symbols} symbols · {project.chunks} chunks
        {project.last_indexed_at ? ` · indexed ${new Date(project.last_indexed_at).toLocaleString()}` : ''}
      </p>
      <div className="row">
        <Link className="button primary" to={`/projects/${encodeURIComponent(project.id)}/chat`}>Open chat</Link>
        <Link className="button" to={`/projects/${encodeURIComponent(project.id)}`}>Module map</Link>
        <button type="button" disabled={project.indexing} onClick={() => onReindex(project.id)}>Reindex</button>
        <button type="button" className="danger" onClick={() => onDelete(project)}>Delete index</button>
      </div>
    </article>
  )
}

export default function ProjectsPage() {
  const [path, setPath] = useState('')
  const [actionError, setActionError] = useState<unknown>(null)
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: api.projects,
    refetchInterval: (query) => query.state.data?.some((project) => project.indexing) ? 1000 : false,
  })
  const open = useMutation({
    mutationFn: api.openProject,
    onSuccess: async (project) => {
      setPath('')
      setActionError(null)
      await queryClient.invalidateQueries({ queryKey: ['projects'] })
      navigate(`/projects/${encodeURIComponent(project.id)}/chat`)
    },
    onError: setActionError,
  })
  const reindex = useMutation({
    mutationFn: (id: string) => api.reindexProject(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['projects'] }),
  })
  const remove = useMutation({
    mutationFn: api.deleteProject,
    onSuccess: async () => {
      setActionError(null)
      await queryClient.invalidateQueries({ queryKey: ['projects'] })
    },
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    const value = path.trim()
    if (value) open.mutate(value)
  }

  function deleteProject(project: ProjectRecord) {
    const approved = window.confirm(
      `Delete the local index for "${project.name}"? This removes only EIH's index and its eih_project collection. Your project files will not be changed.`,
    )
    if (approved) remove.mutate(project.id)
  }

  return (
    <div className="page projects-page">
      <header className="page-heading">
        <div>
          <h1>Projects</h1>
          <p className="lead">Open a folder on this computer. Project code stays local and is only read by EIH.</p>
        </div>
      </header>

      <section className="project-open card">
        <h2>Open a project folder</h2>
        <form className="row" onSubmit={submit}>
          <label className="project-path-field">
            Project folder path
            <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="C:\Users\you\source\my-project"
                   autoComplete="off" spellCheck={false} required aria-label="Project folder path" />
          </label>
          <button type="submit" className="primary" disabled={!path.trim() || open.isPending}>
            {open.isPending ? 'Opening…' : 'Open project'}
          </button>
        </form>
        <p className="fine">Use an absolute Windows path. EIH indexes the folder locally; it does not edit your project.</p>
        {actionError !== null && <ErrorBox error={actionError} />}
      </section>

      <section className="project-list-section">
        <h2>Recent projects</h2>
        {projects.isLoading && <Loading what="Loading projects" />}
        {projects.isError && <ErrorBox error={projects.error} />}
        {projects.data?.length === 0 && <Empty>No projects opened yet. Enter a folder path above to begin.</Empty>}
        <div className="project-cards">
          {projects.data?.map((project) => (
            <ProjectCard key={project.id} project={project}
                         onReindex={(id) => reindex.mutate(id)} onDelete={deleteProject} />
          ))}
        </div>
        {reindex.isError && <ErrorBox error={reindex.error} />}
        {remove.isError && <ErrorBox error={remove.error} />}
      </section>
    </div>
  )
}
