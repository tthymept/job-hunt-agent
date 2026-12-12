import { useEffect, useState } from 'react'

import { apiFetch, readResult, blockedForGuest, JSON_HEADERS } from '../api'
import Plan from './Plan'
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

const EVIDENCE_MARK = { strong: '✓', partial: '~', gap: '✗' }
const STRENGTH_LABEL = { strong: 'Proven', partial: 'Partly proven', gap: 'Missing' }
const KIND_LABEL = { must: 'Required', nice: 'Nice to have' }

// One requirement: a line you can open to see why, and the facts that prove it
function RequirementRow({ e }) {
  return (
    <details className={`req-row evidence-${e.strength}`}>
      <summary>
        <span className="fit-mark" aria-label={STRENGTH_LABEL[e.strength]}>{EVIDENCE_MARK[e.strength]}</span>
        <span className="req-text">{e.requirement}</span>
        <span className={`req-kind ${e.kind}`}>{KIND_LABEL[e.kind]}</span>
      </summary>
      <div className="req-body">
        <div className="req-status">{STRENGTH_LABEL[e.strength]}: {e.explanation}</div>
        {e.facts.length > 0 && (
          <div className="req-evidence">
            <div className="req-label">Shown by your facts (already on My CV → Facts, nothing to add):</div>
            <ul>{e.facts.map(f => <li key={f.id}>{f.text}</li>)}</ul>
          </div>
        )}
        {e.coverLetterHint && <div className="evidence-hint">For your cover letter: {e.coverLetterHint}</div>}
      </div>
    </details>
  )
}

// How much of the job your confirmed facts prove (the evidence mapper agent).
// A summary that's always visible, then one dropdown per requirement.
function RequirementsMatch({ evidence, fit }) {
  if (!evidence) return null
  if (evidence.length === 0) {
    return <p className="fit-note">The job description lists no skill or experience requirements to match.</p>
  }
  const count = s => evidence.filter(e => e.strength === s).length
  const missingRequired = evidence.filter(e => e.strength === 'gap' && e.kind === 'must')
  const missingNice = evidence.filter(e => e.strength === 'gap' && e.kind === 'nice')
  return (
    <div className="card evidence-card">
      <div className="fit-head">
        <h4>Requirements match</h4>
        {fit && <span className={`match-score tier-${fit.tier}`}>{Math.round(fit.score * 100)}% match</span>}
      </div>
      <p className="fit-note match-explain">
        How much of this job your confirmed facts prove. Required items count double.
      </p>
      <p className="match-summary">
        <span className="evidence-strong">✓ {count('strong')} proven</span>
        <span className="evidence-partial">~ {count('partial')} partly</span>
        <span className="evidence-gap">✗ {count('gap')} missing</span>
      </p>
      {missingRequired.length > 0 && (
        <div className="match-missing">
          <b>Missing (required):</b> {missingRequired.map(e => e.requirement).join('; ')}.
          {' '}None of your confirmed facts shows {missingRequired.length === 1 ? 'this' : 'these'}. If you have
          the experience, add it as a fact on My CV; if not, open the item for a cover-letter idea.
        </div>
      )}
      {missingNice.length > 0 && (
        <div className="fit-note">Missing (nice to have): {missingNice.map(e => e.requirement).join('; ')}.</div>
      )}
      <details className="req-list">
        <summary>See all {evidence.length} requirements</summary>
        {evidence.map(e => <RequirementRow key={e.requirement} e={e} />)}
      </details>
    </div>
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
              <td>
                {n.note || (n.status === 'skipped' ? 'skipped' : '')}
                {/* An agent step's tool calls, in the order it made them */}
                {n.tools?.length > 0 && (
                  <ol className="run-tools">
                    {n.tools.map((t, i) => (
                      <li key={i}><code>{t.tool}({Object.values(t.args).map(v => JSON.stringify(v)).join(', ')})</code> → {t.result}</li>
                    ))}
                  </ol>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {total && (
        <p className="fit-note">
          Total: {total.llmCalls} AI calls, {(total.tokensIn + total.tokensOut).toLocaleString()} tokens.
          {' '}Run by {run.engine === 'langgraph' ? 'LangGraph (a graph that pauses for your review)' : 'plain Python (steps in order)'}.
        </p>
      )}
    </details>
  )
}

// The new tailoring: a run of steps on the server, shown as it goes.
// held: the fit check blocked this job and the user hasn't chosen to go on.
// cvSources: tracked jobs with a CV in My Uploads, which a run can start from
// instead of the master CV: [{trackingId, label, pdf, current}]
export default function TailorRun({ trackingId, cvSources = [], held, tailorAnyway, onTailorAnyway }) {
  const [startFrom, setStartFrom] = useState('master') // 'master', or the tracking id of the job whose CV to use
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
        body: JSON.stringify(startFrom === 'master'
          ? { tailorAnyway, startFrom: 'master' }
          : { tailorAnyway, startFrom: 'job', sourceTrackingId: Number(startFrom) }),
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
      {cvSources.length > 0 && (
        <div className="run-start-from">
          <label className="fit-note" htmlFor={`start-from-${trackingId}`}>Start from</label>
          <select id={`start-from-${trackingId}`} value={startFrom} onChange={e => setStartFrom(e.target.value)}>
            <option value="master">My master CV</option>
            {cvSources.map(s => (
              <option key={s.trackingId} value={s.trackingId} disabled={!s.pdf}>
                {s.current ? "This job's uploaded CV" : `CV uploaded for ${s.label}`}{s.pdf ? '' : ' (Word file: upload a PDF to use it)'}
              </option>
            ))}
          </select>
        </div>
      )}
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
          {run.status === 'done' && run.startFrom && (
            <p className="fit-note">
              Tailored from {run.startFrom === 'job' ? `the CV uploaded for ${run.sourceLabel}` : 'your master CV'}.
            </p>
          )}
          {run.status === 'done' && <RequirementsMatch evidence={run.result?.evidence} fit={run.result?.fit} />}
          {/* Runs from step 8 on have a plan; older runs had suggested bullets */}
          {run.status === 'done' && run.result?.plan && <Plan run={run} trackingId={trackingId} onRunUpdate={setRun} />}
          {suggestions && <SuggestionList groups={suggestions} />}
          {!live && <HowItWasMade run={run} />}
        </>
      )}
    </div>
  )
}
