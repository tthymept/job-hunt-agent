import { useState, useEffect } from 'react'

import { API, apiFetch, readJson, accessKeyHeaders, blockedForGuest, openFileLink } from '../api'
import PdfViewer from '../components/PdfViewer'
import AboutMe from './AboutMe'
import Facts from './Facts'
import Icon from './Icon'
import Rules from './Rules'

function formatDate(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
}

// Line widths for the blurred page a guest sees: name, contact line, then sections
const GHOST_CV_LINES = [
  '34%', '62%',
  '18%', '92%', '80%', '56%',
  '22%', '88%', '84%', '90%', '70%',
  '26%', '94%', '86%', '90%', '78%', '88%', '64%',
]

// The PDF and its text never reach a guest, so this stands in for the preview
function LockedCv() {
  return (
    <div className="card pdf-card">
      <div className="pdf-pages">
        <div className="pdf-page locked locked-cv">
          <div className="locked-ghost" aria-hidden="true">
            {GHOST_CV_LINES.map((width, i) => (
              <div className="ghost-line" key={i} style={i < 2 ? { justifyContent: 'center' } : undefined}>
                <span style={{ width }} />
              </div>
            ))}
          </div>
          <div className="locked-msg">
            <span className="locked-text"><Icon name="lock" size={15} /> <b>CV preview</b> hidden in guest view</span>
            <button className="btn sm primary" onClick={blockedForGuest}>Enter access key</button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default function CVPage() {
  // null while loading, { exists: false } when no CV, otherwise the saved CV
  const [cv, setCv] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [message, setMessage] = useState(null)
  const [view, setView] = useState('cv') // 'cv', 'facts', 'rules' or 'about'
  // The fact bank: null while loading
  const [facts, setFacts] = useState(null)
  const [factsLocked, setFactsLocked] = useState(false)
  const [factsError, setFactsError] = useState(null)
  // The CV rules: null while loading
  const [rules, setRules] = useState(null)
  const [companyTypes, setCompanyTypes] = useState({})
  const [rulesLocked, setRulesLocked] = useState(false)
  const [rulesError, setRulesError] = useState(null)
  // Set after an upload, to point at the Facts tab as the next step
  const [justUploaded, setJustUploaded] = useState(false)

  // Load the saved CV from the backend every time this page opens,
  // so it is still there after a reload or switching tabs
  useEffect(() => {
    apiFetch(`/api/cv`)
      .then(readJson)
      .then(setCv)
      .catch(() => setMessage('Could not load your CV. Is the backend running?'))
    apiFetch(`/api/facts`)
      .then(readJson)
      .then(data => {
        setFacts(data.facts)
        setFactsLocked(!!data.locked)
      })
      .catch(() => setFactsError('Could not load your facts. If this is a new setup, run migrations/009_fact_bank.sql in Supabase.'))
    apiFetch(`/api/rules`)
      .then(readJson)
      .then(data => {
        setRules(data.rules)
        setCompanyTypes(data.companyTypes)
        setRulesLocked(!!data.locked)
      })
      .catch(() => setRulesError('Could not load your rules. If this is a new setup, run migrations/010_user_rules.sql in Supabase.'))
  }, [])

  async function uploadFile(file) {
    if (!file || blockedForGuest()) return
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setMessage('Please upload a PDF file.')
      return
    }
    if (file.size > 10 * 1024 * 1024) {
      setMessage('That file is over 10 MB.')
      return
    }
    setUploading(true)
    setMessage(null)
    const formData = new FormData()
    formData.append('file', file)
    try {
      const res = await apiFetch(`/api/cv`, { method: 'POST', body: formData })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Upload failed')
      setCv(data)
      if (data.warning) setMessage(data.warning)
      else setJustUploaded(true)
    } catch (err) {
      setMessage(err.message)
    } finally {
      setUploading(false)
    }
  }

  function handleFileChange(e) {
    uploadFile(e.target.files[0])
    e.target.value = '' // lets the same file be picked again later
  }

  // Stops the file picker from opening for a guest, who can't upload anyway
  function guardPicker(e) {
    if (blockedForGuest()) e.preventDefault()
  }

  function handleDrop(e) {
    e.preventDefault()
    uploadFile(e.dataTransfer.files[0])
  }

  function downloadCv() {
    if (blockedForGuest()) return
    if (cv?.exists) openFileLink(`/api/cv/file-link`)
  }

  const hasCv = cv?.exists
  const locked = cv?.locked // guest view: the file details only, no preview or text
  const sections = cv?.structure?.sections || []
  const fileMeta = [
    cv?.updatedAt && `Updated ${formatDate(cv.updatedAt)}`,
    cv?.sizeKb && `${cv.sizeKb} KB`,
  ].filter(Boolean).join(' · ')
  const toConfirm = facts ? facts.filter(f => !f.confirmed).length : 0

  return (
    <section>
      <div className="pagehead">
        <div>
          <h1>My CV</h1>
          <p>Upload one master CV to preview, download, and tailor for applications.</p>
        </div>
        <button className="btn primary" disabled={!hasCv} onClick={downloadCv}><Icon name="download" /> Download</button>
      </div>

      <div className="page-tabs" role="tablist" aria-label="My CV sections">
        <button role="tab" aria-selected={view === 'cv'} className={`drawer-tab${view === 'cv' ? ' active' : ''}`} onClick={() => setView('cv')}>
          CV
        </button>
        <button role="tab" aria-selected={view === 'facts'} className={`drawer-tab${view === 'facts' ? ' active' : ''}`} onClick={() => setView('facts')}>
          Facts{toConfirm > 0 && <span className="tab-count" title="Facts to confirm">{toConfirm}</span>}
        </button>
        <button role="tab" aria-selected={view === 'rules'} className={`drawer-tab${view === 'rules' ? ' active' : ''}`} onClick={() => setView('rules')}>
          Rules
        </button>
        <button role="tab" aria-selected={view === 'about'} className={`drawer-tab${view === 'about' ? ' active' : ''}`} onClick={() => setView('about')}>
          About me
        </button>
      </div>

      {view === 'about' && <AboutMe />}

      {view === 'facts' && (
        <Facts facts={facts} setFacts={setFacts} locked={factsLocked} loadError={factsError} hasCv={!!hasCv} />
      )}

      {view === 'rules' && (
        <Rules rules={rules} setRules={setRules} companyTypes={companyTypes} locked={rulesLocked} loadError={rulesError} />
      )}

      {view === 'cv' && <>
        {justUploaded && (
          <div className="card cv-next">
            <span>Your CV is read. Next, check the facts in it so tailoring can use them.</span>
            <button className="btn sm primary" onClick={() => { setJustUploaded(false); setView('facts') }}>Go to Facts</button>
          </div>
        )}

        <label
          className="dropzone"
          htmlFor="fileInput"
          style={{ display: 'block' }}
          onClick={guardPicker}
          onDragOver={e => e.preventDefault()}
          onDrop={handleDrop}
        >
          <div className="ic"><Icon name="upload" size={22} /></div>
          <div>
            <strong>{uploading ? 'Uploading and reading your CV…' : <>Drop your CV here or <u>browse files</u></>}</strong>
          </div>
          <div style={{ fontSize: 12, marginTop: 4 }}>PDF · Maximum 10 MB</div>
          <input
            id="fileInput"
            type="file"
            style={{ display: 'none' }}
            accept="application/pdf,.pdf"
            disabled={uploading}
            onChange={handleFileChange}
          />
        </label>

        {message && <div style={{ color: '#991b1b', fontSize: 13, margin: '12px 0' }}>{message}</div>}

        {hasCv && (
          <div className="fileinfo">
            <div>
              <span className="name"><Icon name="file" /> {cv.fileName}</span>
              {fileMeta && <span className="sub">{fileMeta}</span>}
            </div>
            <div className="actions">
              <label className="btn sm" htmlFor="fileInput" style={{ cursor: 'pointer' }} onClick={guardPicker}><Icon name="refresh" size={13} /> Replace</label>
              <button className="btn sm" onClick={downloadCv}><Icon name="download" size={13} /> Download</button>
            </div>
          </div>
        )}

        {cv && !hasCv && (
          <div className="card" style={{ padding: 30, textAlign: 'center', color: 'var(--sub)', fontSize: 13.5 }}>
            No CV uploaded yet. Upload a PDF above and a preview will appear here.
          </div>
        )}

        {hasCv && locked && <LockedCv />}

        {hasCv && !locked && (
          <div className="card pdf-card">
            {/* updatedAt in the URL makes the browser fetch the new file after a replace */}
            <PdfViewer
              url={`${API}/api/cv/file?v=${encodeURIComponent(cv.updatedAt || '')}`}
              headers={accessKeyHeaders()}
            />
          </div>
        )}

        {hasCv && !locked && sections.length === 0 && (
          <div className="card" style={{ padding: 20, textAlign: 'center', color: 'var(--sub)', fontSize: 13.5, marginTop: 16 }}>
            Your CV is saved, but its text hasn't been read yet, so tailoring won't work. Replace it to try again.
          </div>
        )}

        {hasCv && sections.length > 0 && (
          <details className="cv-text">
            <summary>Text read from your CV (what the tailor agent works from)</summary>
            <div className="card" style={{ background: 'var(--row-hover)' }}>
              <div className="resume">
                {sections.map((s, i) => (
                  <div key={i}>
                    <h3>{s.title}</h3>
                    {(s.entries || []).map((e, j) => {
                      const label = [e.heading, e.subheading].filter(Boolean).join(' — ')
                      return (
                        <div key={j}>
                          {label && label !== s.title && (
                            <div className="entry">
                              {label}
                              {e.dates && <span>{e.dates}</span>}
                            </div>
                          )}
                          {e.bullets?.length > 0 && (
                            <ul>{e.bullets.map((b, k) => <li key={k}>{b}</li>)}</ul>
                          )}
                        </div>
                      )
                    })}
                  </div>
                ))}
              </div>
            </div>
          </details>
        )}
      </>}
    </section>
  )
}