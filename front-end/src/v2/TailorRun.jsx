import { useEffect, useState } from 'react'

import { apiFetch, readResult, blockedForGuest, JSON_HEADERS } from '../api'
import SuggestionList from './Suggestions'

const POLL_MS = 2000
const LIVE = ['queued', 'running']
const MARK = { pending: '○', running: '⟳', done: '✓', stopped: '■', failed: '✕', skipped: '–' }

function stoppedMessage(reason) {
  if (!reason) return null
  if (reason === 'blocked') return 'Stopped after the fit check: it found a blocker. Choose Tailor anyway to go on.'
  if (reason.startsWith('budget')) return `Stopped: the run ${reason.replace('budget: ', '')}.`
  if (reason === 'rate_limited') {
    return "Stopped: Gemini's limit was reached and didn't clear after a couple of minutes. " +
      'If it keeps happening, the daily limit is probably used up: try again later.'
  }
  if (reason.startsWith('interrupted')) return 'The run stopped before finishing (the server may have restarted). Run it again.'
  return `Something went wrong: ${reason.replace('error: ', '')}`
}

// One row per step: what it is, how it went, how long it took
function Steps({ nodes }) {
  return (
    <ol className="run-steps">
      {nodes.map(n => (
        <li key={n.node} className={`run-step ${n.status}`}>
          <span className="run-mark" aria-label={n.status}>{MARK[n.status] || '○'}</span>
          <span className="run-label">{n.label}{n.status === 'running' && '…'}</span>
          {n.seconds !== undefined && <span className="run-time">{n.seconds}s</span>}
        </li>
      ))}
    </ol>
  )
}

// Each step's numbers, for debugging and demos
function HowItWasMade({ run }) {
  const total = run.usage
  return (
    <details className="run-trace">
      <summary>How this was made</summary>
      <table>
        <thead>
          <tr><th>Step</th><th>Time</th><th>AI calls</th><th>Tokens</th><th>Note</th></tr>
        </thead>
        <tbody>
          {run.nodes.map(n => (
            <tr key={n.node}>
              <td>{n.label}</td>
              <td>{n.seconds !== undefined ? `${n.seconds}s` : ''}</td>
              <td>{n.llmCalls ?? ''}</td>
              <td>{n.tokensIn !== undefined ? (n.tokensIn + n.tokensOut).toLocaleString() : ''}</td>
              <td>{n.note || (n.status === 'skipped' ? 'skipped' : '')}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {total && (
        <p className="fit-note">
          Total: {total.llmCalls} AI calls, {(total.tokensIn + total.tokensOut).toLocaleString()} tokens.
        </p>
      )}
    </details>
  )
}

// The new tailoring: a run of steps on the server, shown as it goes.
// held: the fit check blocked this job and the user hasn't chosen to go on.
export default function TailorRun({ trackingId, held, tailorAnyway, onTailorAnyway }) {
  const [run, setRun] = useState(undefined) // undefined while loading, null when never run
  const [error, setError] = useState(null)
  const [starting, setStarting] = useState(false)

  // Load the latest run, then keep polling while it's going
  useEffect(() => {
    let timer
    let cancelled = false
    async function load() {
      try {
        const data = await readResult(await apiFetch(`/api/tracker/${trackingId}/tailor-run`), 'Could not load the run.')
        if (cancelled) return
        setRun(data.run ?? null)
        if (data.run && LIVE.includes(data.run.status)) timer = setTimeout(load, POLL_MS)
      } catch (err) {
        if (!cancelled) setError(err.message)
      }
    }
    load()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [trackingId, run?.runId, run && LIVE.includes(run.status)])

  async function start() {
    if (blockedForGuest()) return
    setStarting(true)
    setError(null)
    try {
      const res = await apiFetch(`/api/tracker/${trackingId}/tailor-run`, {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify({ tailorAnyway }),
      })
      setRun((await readResult(res, 'Could not start tailoring.')).run)
    } catch (err) {
      setError(err.message)
    } finally {
      setStarting(false)
    }
  }

  if (run === undefined && !error) return <div className="none">Loading…</div>

  const live = run && LIVE.includes(run.status)
  const suggestions = run?.status === 'done' ? run.result?.suggestions : null

  return (
    <div className="tailor-run">
      <div className="run-actions">
        {held ? (
          <button className="btn sm" title="The fit check found a blocker" onClick={onTailorAnyway}>Tailor anyway</button>
        ) : (
          <button className={`btn sm${run ? '' : ' primary'}`} disabled={starting || live} onClick={start}>
            {live ? 'Tailoring…' : starting ? 'Starting…' : run ? 'Run again' : 'Tailor my CV'}
          </button>
        )}
        {run?.status === 'queued' && <span className="fit-note">Starting (after any other job's run finishes)…</span>}
        {run?.status === 'running' && <span className="fit-note">You can close this and come back.</span>}
      </div>
      {error && <p className="url-msg">{error}</p>}
      {!run && !error && (
        <div className="none">Not run yet. Tailor my CV runs each step on the server and shows its progress here.</div>
      )}
      {run && (
        <>
          <Steps nodes={run.nodes} />
          {stoppedMessage(run.stoppedReason) && <p className="run-stopped">{stoppedMessage(run.stoppedReason)}</p>}
          {suggestions && <SuggestionList groups={suggestions} />}
          {!live && <HowItWasMade run={run} />}
        </>
      )}
    </div>
  )
}
