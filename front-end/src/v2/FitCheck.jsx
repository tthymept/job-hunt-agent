import { useEffect, useState } from 'react'

import { apiFetch, readResult } from '../api'

const OVERALL_LABEL = { eligible: 'Eligible', check: 'Check this', blocked: 'Blocked' }
const STATUS_MARK = { pass: '✓', warn: '!', block: '✕', unknown: '?' }
const NOT_STATED = 'Not stated in the job description.'

// Is the user eligible for this job, and why? The server reads the job
// description once (saved until it's edited) and decides in code. onResult gets
// the overall verdict, so the tab can hold tailoring back for a blocked job.
export default function FitCheck({ trackingId, jd, onResult }) {
  const [fit, setFit] = useState(null)
  const [error, setError] = useState(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    setFit(null)
    setError(null)
    apiFetch(`/api/tracker/${trackingId}/fit`)
      .then(res => readResult(res, 'The fit check failed.'))
      .then(data => {
        if (cancelled) return
        setFit(data)
        onResult?.(data.overall || null)
      })
      .catch(err => !cancelled && setError(err.message))
    return () => { cancelled = true }
    // jd: an edited description is read again
  }, [trackingId, jd, attempt])

  if (error) {
    return (
      <div className="card fit-card">
        <div className="fit-head"><h4>Fit check</h4></div>
        <p className="fit-note">{error}</p>
        <button className="btn sm" onClick={() => setAttempt(a => a + 1)}>Try again</button>
      </div>
    )
  }
  if (!fit) {
    return (
      <div className="card fit-card">
        <div className="fit-head"><h4>Fit check</h4></div>
        <p className="fit-note">Reading the job description…</p>
      </div>
    )
  }
  if (fit.locked) return null
  if (fit.noDescription) {
    return (
      <div className="card fit-card">
        <div className="fit-head"><h4>Fit check</h4></div>
        <p className="fit-note">No job description to check. Use Edit job to add one.</p>
      </div>
    )
  }

  // Checks the JD says nothing about go on one line; the rest get a row each
  const notStated = fit.checks.filter(c => c.status === 'unknown' && c.reason === NOT_STATED)
  const shown = fit.checks.filter(c => !notStated.includes(c))
  const needsAboutMe = shown.some(c => c.status === 'unknown')

  return (
    <div className={`card fit-card ${fit.overall}`}>
      <div className="fit-head">
        <h4>Fit check</h4>
        <span className={`fit-pill ${fit.overall}`}>{OVERALL_LABEL[fit.overall]}</span>
      </div>
      <div className="fit-meta">
        {fit.roleTitle} · {fit.companyTypeLabel} · {fit.requirements} requirement{fit.requirements === 1 ? '' : 's'} found
      </div>
      <ul className="fit-checks">
        {shown.map(c => (
          <li key={c.name} className={`fit-check ${c.status}`}>
            <span className="fit-mark" aria-label={c.status}>{STATUS_MARK[c.status]}</span>
            <div>
              <b>{c.name}</b> {c.reason}
              {c.quote && <q className="fit-quote">{c.quote}</q>}
            </div>
          </li>
        ))}
      </ul>
      {notStated.length > 0 && (
        <p className="fit-note">Not stated in the JD: {notStated.map(c => c.name.toLowerCase()).join(', ')}.</p>
      )}
      {needsAboutMe && <p className="fit-note">Fill in My CV → About me so every check can run.</p>}
      {fit.advice.length > 0 && (
        <div className="fit-advice">
          {fit.advice.map(a => <p key={a}>{a}</p>)}
        </div>
      )}
    </div>
  )
}
