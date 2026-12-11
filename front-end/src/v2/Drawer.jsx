import { useEffect, useState } from 'react'
import JobDescription from '../components/JobDescription'
import { ST_CLASS } from '../data'
import FitCheck from './FitCheck'
import Icon from './Icon'
import { prettyDay } from './dates'
import Progress from './Progress'
import SuggestionList from './Suggestions'
import TailorRun from './TailorRun'

// The drawer's tabs for a tracked job. Jobs opened from Explore show only the details.
const DRAWER_TABS = [
  { key: 'details', label: 'Details' },
  { key: 'progress', label: 'Progress' },
  { key: 'cv', label: 'Tailored CV' },
]

// The job posting: facts, skills, description, and which dashboard tab it is in
function DetailsTab({ job, tabs, readOnly, onMoveJob }) {
  const facts = [
    ['Location', job.loc],
    ['Duration', job.dur],
    ['Min. duration', job.min],
    ['Deadline', prettyDay(job.dl)],
  ]
  return (
    <>
      <dl className="facts">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value || '—'}</dd>
          </div>
        ))}
        {/* Tracked jobs can be moved to another tab, as long as that tab accepts new jobs */}
        {!readOnly && tabs.length > 1 && (
          <div className="facts-wide">
            <dt><label htmlFor="drawerTab">Tab</label></dt>
            <dd>
              <select id="drawerTab" value={job.tabId} onChange={e => onMoveJob(job.trackingId, Number(e.target.value))}>
                {tabs.map(t => (
                  <option key={t.id} value={t.id} disabled={!t.enabled && t.id !== job.tabId}>
                    {t.name}{t.enabled ? '' : ' (adding off)'}
                  </option>
                ))}
              </select>
            </dd>
          </div>
        )}
      </dl>

      <h4>Required skills</h4>
      <div className="tags">
        {(job.skills || []).map(s => <span className="tag" key={s}>{s}</span>)}
        {(job.skills || []).length === 0 && <span className="none">None listed.</span>}
      </div>

      <h4>Job description</h4>
      <JobDescription text={job.jd} />
    </>
  )
}

// "new" (the step-by-step pipeline) or "classic" (the Generate button), remembered per browser
function savedMode() {
  try {
    return localStorage.getItem('tailor-mode') === 'classic' ? 'classic' : 'new'
  } catch {
    return 'new'
  }
}

// The fit check, then suggested bullets. A job the fit check blocks asks before tailoring.
function TailoredTab({ job, jobs, generating, onGenerate }) {
  const [fit, setFit] = useState(null) // 'eligible', 'check', 'blocked' or null
  const [tailorAnyway, setTailorAnyway] = useState(false)
  const [mode, setMode] = useState(savedMode)

  function chooseMode(next) {
    setMode(next)
    try {
      localStorage.setItem('tailor-mode', next)
    } catch {
      // storage blocked: the choice just isn't remembered
    }
  }

  if (job.locked) {
    return (
      <>
        <h4>Suggested bullets</h4>
        {/* The server leaves the bullets out for a guest: they are the owner's CV */}
        <div className="none">Hidden in guest mode. Enter the access key to see the tailored CV bullets.</div>
      </>
    )
  }
  const held = fit === 'blocked' && !tailorAnyway
  // Jobs with an uploaded CV a run can start from: this job's first, then the rest
  const cvSources = jobs
    .filter(j => j.hasMyUpload)
    .map(j => ({ trackingId: j.trackingId, label: `${j.co} · ${j.title}`, pdf: j.myUploadIsPdf, current: j.trackingId === job.trackingId }))
    .sort((a, b) => b.current - a.current)
  return (
    <>
      <FitCheck trackingId={job.trackingId} jd={job.jd} onResult={setFit} />
      <div className="drawer-row">
        <h4>Suggested bullets</h4>
        <div className="seg" role="group" aria-label="Tailoring version">
          <button className={mode === 'new' ? 'active' : ''} onClick={() => chooseMode('new')}>New</button>
          <button className={mode === 'classic' ? 'active' : ''} onClick={() => chooseMode('classic')}>Classic</button>
        </div>
      </div>
      {mode === 'new' ? (
        <TailorRun
          trackingId={job.trackingId}
          cvSources={cvSources}
          held={held}
          tailorAnyway={tailorAnyway}
          onTailorAnyway={() => setTailorAnyway(true)}
        />
      ) : (
        <>
          <div className="run-actions">
            {held ? (
              <button className="btn sm" title="The fit check found a blocker" onClick={() => setTailorAnyway(true)}>
                Tailor anyway
              </button>
            ) : (
              <button
                className={`btn sm${job.bullets ? '' : ' primary'}`}
                disabled={generating}
                onClick={() => onGenerate(job.trackingId)}
              >
                {generating ? 'Generating…' : job.bullets ? <><Icon name="refresh" size={13} /> Refresh</> : 'Generate'}
              </button>
            )}
          </div>
          {job.bullets
            ? <SuggestionList groups={job.bullets} />
            : <div className="none">Not generated yet. Click Generate to tailor your CV bullets to this job.</div>}
        </>
      )}
    </>
  )
}

// tab / onTabChange: which tab is showing ('details', 'progress' or 'cv'). App
// keeps it, so the note under a status in the table can open a job on Progress.
// jobs: every tracked job, so tailoring can start from another job's uploaded CV
export default function Drawer({ job, jobs = [], tab = 'details', onTabChange, tabs = [], onMoveJob, onClose, onGenerate, onEdit, onStageChange, onNotesChange, generating }) {
  // Jobs opened from Explore are flagged readOnly: no tabs, CV suggestions or editing
  const readOnly = job?.readOnly
  const shownTab = readOnly ? 'details' : tab

  // Esc closes the panel while it is open
  useEffect(() => {
    if (!job) return
    const onKey = e => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [job, onClose])

  return (
    <aside className="drawer" aria-hidden={!job}>
      <div className={`drawer-head${job && !readOnly ? ' with-tabs' : ''}`}>
        <button className="iconbtn drawer-close" aria-label="Close details" onClick={onClose}><Icon name="close" /></button>
        <div className="co">{job?.co}</div>
        <h3>{job?.title}</h3>
        {job && !readOnly && job.status && (
          <span className={`status static st-${ST_CLASS[job.status]}`}>{job.status}</span>
        )}
        {job && !readOnly && (
          <div className="drawer-tabs" role="tablist" aria-label="Job sections">
            {DRAWER_TABS.map(t => (
              <button
                key={t.key}
                role="tab"
                aria-selected={shownTab === t.key}
                className={`drawer-tab${shownTab === t.key ? ' active' : ''}`}
                onClick={() => onTabChange(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="drawer-body" role={readOnly ? undefined : 'tabpanel'}>
        {job && shownTab === 'details' && <DetailsTab job={job} tabs={tabs} readOnly={readOnly} onMoveJob={onMoveJob} />}
        {job && shownTab === 'progress' && <Progress job={job} onStageChange={onStageChange} onNotesChange={onNotesChange} />}
        {/* key: another job starts with its own fit check and no "tailor anyway" */}
        {job && shownTab === 'cv' && <TailoredTab key={job.trackingId} job={job} jobs={jobs} generating={generating} onGenerate={onGenerate} />}
      </div>
      <div className="drawer-foot">
        <button className="btn" disabled={!job?.applyLink} onClick={() => job?.applyLink && window.open(job.applyLink, '_blank')}>
          <Icon name="external" size={15} /> Open posting
        </button>
        {!readOnly && (
          <button className="btn primary" onClick={() => job && onEdit(job)}><Icon name="pencil" size={15} /> Edit job</button>
        )}
      </div>
    </aside>
  )
}
