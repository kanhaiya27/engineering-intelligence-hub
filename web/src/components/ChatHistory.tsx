import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { Conversation } from '../api/types'
import { relativeTime } from './chatUtils'
import { Empty, ErrorBox } from './common'

/** History: search (GET /conversations?q=), rename inline (PATCH), delete with a confirm (DELETE). */
export function ChatHistory({ activeId, onNew, onDeletedActive, onPick }: {
  activeId?: string
  onNew: () => void
  onDeletedActive: () => void
  onPick?: () => void
}) {
  const qc = useQueryClient()
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [err, setErr] = useState<unknown>(null)
  const [, tick] = useState(0)
  const editingRef = useRef<string | null>(null) // Enter then blur must save once

  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 250)
    return () => clearTimeout(t)
  }, [search])
  useEffect(() => { // keep "2 min ago" current
    const t = setInterval(() => tick((n) => n + 1), 60_000)
    return () => clearInterval(t)
  }, [])

  const list = useQuery({ queryKey: ['conversations', q], queryFn: () => api.conversations(q || undefined) })

  async function rename(c: Conversation) {
    if (editingRef.current !== c.id) return
    editingRef.current = null
    const title = draft.trim()
    setEditing(null)
    if (!title || title === c.title) return
    try {
      setErr(null)
      await api.renameConversation(c.id, title)
      qc.setQueriesData<Conversation[]>({ queryKey: ['conversations'] }, (old) => old?.map((x) => (x.id === c.id ? { ...x, title } : x)))
      qc.invalidateQueries({ queryKey: ['conversations'] })
    } catch (e) {
      setErr(e)
    }
  }

  async function remove(c: Conversation) {
    if (!window.confirm(`Delete the chat "${c.title}"? This cannot be undone.`)) return
    try {
      setErr(null)
      await api.deleteConversation(c.id)
      qc.setQueriesData<Conversation[]>({ queryKey: ['conversations'] }, (old) => old?.filter((x) => x.id !== c.id))
      qc.invalidateQueries({ queryKey: ['conversations'] })
      qc.removeQueries({ queryKey: ['conversation', c.id] })
      if (c.id === activeId) onDeletedActive()
    } catch (e) {
      setErr(e)
    }
  }

  return (
    <>
      <button className="primary block" onClick={onNew}>New chat</button>
      <input className="history-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)}
             placeholder="Search chats" aria-label="Search chats" />
      <h4>History</h4>
      {list.isError && <ErrorBox error={list.error} />}
      {err !== null && <ErrorBox error={err} />}
      {list.data?.length === 0 && <Empty>{q ? 'No chat matches.' : 'No conversations yet.'}</Empty>}
      <ul className="conv-list">
        {list.data?.map((c) => (
          <li key={c.id} className={c.id === activeId ? 'active' : ''} aria-current={c.id === activeId ? 'page' : undefined}>
            {editing === c.id ? (
              <input autoFocus value={draft} aria-label="Chat title" maxLength={200}
                     onChange={(e) => setDraft(e.target.value)}
                     onBlur={() => rename(c)}
                     onKeyDown={(e) => {
                       if (e.key === 'Enter') { e.preventDefault(); void rename(c) }
                       if (e.key === 'Escape') { editingRef.current = null; setEditing(null) }
                     }} />
            ) : (
              <>
                <Link to={`/chat/${c.id}`} title={c.title} onClick={onPick}>{c.title}</Link>
                <span className="conv-actions">
                  <button type="button" className="ghost small" aria-label={`Rename ${c.title}`} title="Rename"
                          onClick={() => { setDraft(c.title); editingRef.current = c.id; setEditing(c.id) }}>✎</button>
                  <button type="button" className="ghost small" aria-label={`Delete ${c.title}`} title="Delete"
                          onClick={() => remove(c)}>🗑</button>
                </span>
              </>
            )}
            <span className="fine" title={new Date(c.updated_at).toLocaleString()}>
              {relativeTime(c.updated_at)}{c.message_count !== undefined ? ` · ${c.message_count} msgs` : ''}
            </span>
          </li>
        ))}
      </ul>
    </>
  )
}
