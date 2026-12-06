import { createContext, isValidElement, useContext, useMemo, useState, type ReactElement, type ReactNode } from 'react'
import type { Components } from 'react-markdown'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { copyText, linkCitations, parseCiteHref } from './chatUtils'

export function CopyButton({ text, label = 'Copy', className = '' }: { text: string; label?: string; className?: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  return (
    <button type="button" className={`ghost small ${className}`} aria-label={label}
            onClick={async (e) => {
              e.stopPropagation()
              const ok = await copyText(text)
              setState(ok ? 'copied' : 'failed')
              setTimeout(() => setState('idle'), 1500)
            }}>
      {state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : label}
    </button>
  )
}

export function CodeBlock({ code, lang }: { code: string; lang?: string }) {
  return (
    <div className="codeblock">
      <div className="codeblock-head">
        <span className="codeblock-lang">{lang || 'code'}</span>
        <CopyButton text={code} label="Copy code" />
      </div>
      <pre><code>{code}</code></pre>
    </div>
  )
}

export type CiteStatus = 'valid' | 'invalid' | 'unchecked'

const textOf = (n: ReactNode): string =>
  typeof n === 'string' || typeof n === 'number' ? String(n)
    : Array.isArray(n) ? n.map(textOf).join('')
      : isValidElement(n) ? textOf((n.props as { children?: ReactNode }).children) : ''

type CiteFns = {
  citeStatus: (kind: 'code' | 'okf', ref: string) => CiteStatus
  onCite: (kind: 'code' | 'okf', ref: string) => void
}
const CiteCtx = createContext<CiteFns>({ citeStatus: () => 'unchecked', onCite: () => {} })

function LinkOrCite({ href, children }: { href?: string; children?: ReactNode }) {
  const { citeStatus, onCite } = useContext(CiteCtx)
  const cite = parseCiteHref(href)
  if (!cite) return <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>
  const st = citeStatus(cite.kind, cite.ref)
  return (
    <button type="button" className={`cite-chip cite-${st}`} data-cite={`${cite.kind}:${cite.ref}`}
            title={st === 'invalid' ? 'Not in the evidence given to the model' : `Show ${cite.kind === 'code' ? 'the code' : 'the concept'} in Trace`}
            onClick={(e) => { e.stopPropagation(); onCite(cite.kind, cite.ref) }}>
      {cite.kind === 'code' ? `code ${cite.ref}` : cite.ref.split('/').pop()}
    </button>
  )
}

// Module-level, so the renderers never change: a new `components` object on every render would
// remount every chip and code block (the elapsed counter re-renders 4x a second while streaming).
const COMPONENTS: Components = {
  a: ({ href, children }) => <LinkOrCite href={href}>{children}</LinkOrCite>,
  pre: ({ children }) => {
    const child = (Array.isArray(children) ? children[0] : children) as ReactElement<{ className?: string; children?: ReactNode }>
    const lang = /language-([\w+#.-]+)/.exec(child?.props?.className ?? '')?.[1]
    return <CodeBlock code={textOf(child?.props?.children).replace(/\n$/, '')} lang={lang} />
  },
}

/** An answer from the model: GitHub Markdown, [code:N] / [okf:id] as clickable chips, code blocks with Copy. */
export function AnswerMarkdown({ text, citeStatus, onCite }: { text: string } & CiteFns) {
  const fns = useMemo(() => ({ citeStatus, onCite }), [citeStatus, onCite])
  return (
    <CiteCtx.Provider value={fns}>
      <div className="markdown">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>
          {linkCitations(text)}
        </ReactMarkdown>
      </div>
    </CiteCtx.Provider>
  )
}
