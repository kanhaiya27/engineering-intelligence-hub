import { lazy, Suspense } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { Loading } from './components/common'

// Pages load on demand: the force-graph and chart libraries stay out of the first load.
const ChatPage = lazy(() => import('./pages/ChatPage'))
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const KnowledgePage = lazy(() => import('./pages/KnowledgePage'))
const ReviewPage = lazy(() => import('./pages/ReviewPage'))
const StatusPage = lazy(() => import('./pages/StatusPage'))
const PipelinePage = lazy(() => import('./pages/PipelinePage'))

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <strong className="brand">Engineering Intelligence Hub</strong>
        <nav>
          <NavLink to="/chat">Chat</NavLink>
          <NavLink to="/knowledge">Knowledge</NavLink>
          <NavLink to="/review">Review</NavLink>
          <NavLink to="/pipeline">Pipeline</NavLink>
          <NavLink to="/dashboard">Results</NavLink>
          <NavLink to="/status">Status</NavLink>
        </nav>
      </header>
      <main>
        <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/" element={<Navigate to="/chat" replace />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/chat/:conversationId" element={<ChatPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/review/:proposalId" element={<ReviewPage />} />
          <Route path="/pipeline" element={<PipelinePage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/status" element={<StatusPage />} />
          <Route path="*" element={<div className="state">Page not found.</div>} />
        </Routes>
        </Suspense>
      </main>
    </div>
  )
}
