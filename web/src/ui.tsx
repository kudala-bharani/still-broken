import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import {
  AlertCircle,
  ArrowUpRight,
  Check,
  CheckCheck,
  CircleCheck,
  CircleSlash,
  CircleX,
  Copy,
  Loader2,
  Minus,
  X,
} from 'lucide-react'
import type { ReleaseStatus, Report, Decision } from './types'

export const cls = (...values: (string | false | undefined | null)[]) => values.filter(Boolean).join(' ')
export const pretty = (id: string) => id.replace(/[-_]/g, ' ').replace(/^./, (c) => c.toUpperCase())
export const ms = (t: number) => (t < 1 ? '<1 ms' : t >= 1000 ? `${(t / 1000).toFixed(2)} s` : `${t} ms`)
export const niceDate = (s: string) =>
  new Date(s).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  })
export const errorMessage = (e: unknown) =>
  e instanceof Error && !/fetch|network/i.test(e.message)
    ? e.message
    : 'Unable to reach the local service. Check that it is running and retry.'
export const resultLabels: Record<Decision['code'], string> = {
  verified: 'Verified pass',
  partial: 'Partial failure',
  reproduced: 'Reproduced',
  not_reproduced: 'Not reproduced',
  limited: 'No upgrade',
  inconclusive: 'Inconclusive',
}
export const tone = (decision: Decision) =>
  decision.code === 'verified'
    ? 'pass'
    : decision.code === 'reproduced'
      ? 'fail'
      : decision.code === 'partial' || decision.code === 'limited'
        ? 'partial'
        : 'neutral'

export function Dialog({
  title,
  children,
  onClose,
  className = '',
  kicker,
  actions,
}: {
  title: string
  children: ReactNode
  onClose: () => void
  className?: string
  kicker?: string
  actions?: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const el = ref.current!
    const focus = document.activeElement as HTMLElement | null
    el.showModal()
    el.querySelector<HTMLElement>('[data-initial]')?.focus()
    return () => {
      el.close()
      if (focus?.isConnected) focus.focus({ preventScroll: true })
    }
  }, [])
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      className={cls('dialog', className)}
      onCancel={(ev) => {
        ev.preventDefault()
        onClose()
      }}
      onClick={(ev) => {
        if (ev.target !== ev.currentTarget) return
        const { clientX: x, clientY: y } = ev
        const rect = ev.currentTarget.getBoundingClientRect()
        if (x < rect.left || x > rect.right || y < rect.top || y > rect.bottom) onClose()
      }}
    >
      <div className="dialog-head">
        <div>
          {kicker && <div className="eyebrow">{kicker}</div>}
          <h2 id={id}>{title}</h2>
        </div>
        <div className="actions">
          {actions}
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close dialog">
            <X />
          </button>
        </div>
      </div>
      {children}
    </dialog>
  )
}

export function CopyButton({
  text,
  label = 'Copy',
  className = '',
  iconOnly = false,
}: {
  text: string
  label?: string
  className?: string
  iconOnly?: boolean
}) {
  const [status, setStatus] = useState<'ready' | 'copied' | 'error'>('ready')
  const timeout = useRef<number | undefined>(undefined)
  useEffect(() => () => clearTimeout(timeout.current), [])
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setStatus('copied')
    } catch {
      setStatus('error')
    }
    clearTimeout(timeout.current)
    timeout.current = window.setTimeout(() => setStatus('ready'), 2400)
  }
  const message = status === 'copied' ? 'Copied' : status === 'error' ? 'Could not copy' : label
  return (
    <button
      type="button"
      className={cls('btn', className, status === 'copied' && 'copied', iconOnly && 'square')}
      title={message}
      aria-label={message}
      onClick={copy}
      disabled={!text}
    >
      {status === 'copied' ? <CheckCheck /> : status === 'error' ? <AlertCircle /> : <Copy />}
      <span className={cls(iconOnly && 'sr-only')} aria-live="polite">
        {message}
      </span>
    </button>
  )
}

export function Notice({ children, error = false }: { children: ReactNode; error?: boolean }) {
  return (
    <div className={cls('notice', error && 'error')} role={error ? 'alert' : 'status'}>
      <AlertCircle />
      {children}
    </div>
  )
}

export function Loading({ children }: { children: ReactNode }) {
  return (
    <span role="status" className="loading">
      <Loader2 className="spin" />
      {children}
    </span>
  )
}

export function Status({ value, compact = false }: { value: ReleaseStatus; compact?: boolean }) {
  const Icon = { pass: Check, fail: X, partial: Minus, error: AlertCircle }[value]
  return (
    <span className={cls('status', value)}>
      <Icon />
      {!compact && <span>{pretty(value)}</span>}
    </span>
  )
}

export function DecisionIcon({ decision }: { decision: Decision }) {
  const Icon =
    decision.code === 'verified'
      ? CircleCheck
      : decision.code === 'reproduced'
        ? CircleX
        : decision.code === 'not_reproduced'
          ? CircleSlash
          : AlertCircle
  return <Icon className={cls('decision-icon', tone(decision))} />
}

export function External({
  href,
  children,
  className = '',
}: {
  href: string
  children: ReactNode
  className?: string
}) {
  if (!/^https:\/\/(?:github\.com|pypi\.org|docs\.python\.org|developer\.apple\.com)\//i.test(href))
    return <span>{children}</span>
  return (
    <a className={cls('external', className)} href={href} target="_blank" rel="noopener noreferrer">
      {children}
      <ArrowUpRight aria-hidden="true" />
    </a>
  )
}

export function sourceLabel(r: Report) {
  if (!r.repository) return r.package ?? 'Pasted report'
  return `${r.repository}${r.number ? ' #' + r.number : ''}`
}

export function CodeBlock({ source, title = 'Python' }: { source: string; title?: string }) {
  const lines = source.trimEnd().split('\n')
  const tokens =
    /(#[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:def|class|if|else|from|import|return|assert|raise|for|in|is|None|True|False|pass|with|as|not|lambda)\b|\b[0-9]+\b)/g
  return (
    <div className="code">
      <div>
        <span>{title}</span>
        <CopyButton iconOnly className="ghost" text={source} label="Copy code" />
      </div>
      <pre tabIndex={0} aria-label={title + ' source'}>
        <code>
          {lines.map((line, i) => (
            <div key={i} className="code-line">
              <span aria-hidden="true">{i + 1}</span>
              {line.split(tokens).map((part, j) =>
                j % 2 === 0 ? (
                  part
                ) : (
                  <span
                    key={j}
                    className={
                      part.startsWith('#')
                        ? 'comment'
                        : /^['"]/.test(part)
                          ? 'str'
                          : /^\d/.test(part)
                            ? 'num'
                            : 'kw'
                    }
                  >
                    {part}
                  </span>
                ),
              )}
            </div>
          ))}
        </code>
      </pre>
    </div>
  )
}

export function readSetting<T>(key: string, fallback: T): T {
  try {
    const value = localStorage.getItem('stillbroken.v1.' + key)
    if (value !== null) return JSON.parse(value) as T
  } catch {
    /* Storage is optional. */
  }
  return fallback
}
export function saveSetting(key: string, value: unknown) {
  try {
    localStorage.setItem('stillbroken.v1.' + key, JSON.stringify(value))
    return true
  } catch {
    return false
  }
}
