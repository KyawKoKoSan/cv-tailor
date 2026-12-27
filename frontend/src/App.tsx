import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  BriefcaseBusiness,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleHelp,
  ClipboardCheck,
  FileCheck2,
  FileText,
  Gauge,
  LoaderCircle,
  Plus,
  RefreshCw,
  Sparkles,
  Upload,
  UserRound,
  X,
} from 'lucide-react'
import { api, ApiError } from './api'
import { newBullet, requiredFieldError, withoutBlankClaims } from './cvDocument'
import type {
  Application,
  ApplicationStatus,
  Batch,
  CvClaim,
  CvDocument,
  CvDraft,
  CvExperience,
  EvidenceSource,
  EvidenceText,
  Job,
  JobEvidenceText,
  JobRequirement,
  MatchResult,
  Profile,
  Role,
} from './types'
import './App.css'

type View = 'overview' | 'profile' | 'jobs' | 'applications'
type SavedJob = { id: string; title: string; company: string }
type CvCollectionKey = 'skills' | 'education' | 'languages' | 'projects' | 'certifications' | 'awards' | 'publications'

const PROFILE_KEY = 'cv-tailor.profile-id'
const PROFILE_PENDING_EXTRACTION_KEY = 'cv-tailor.profile-pending-extraction-id'
const JOBS_KEY = 'cv-tailor.saved-jobs'
const ACTIVE_JOB_KEY = 'cv-tailor.active-job-id'
const BATCH_KEY = 'cv-tailor.batch-id'
const BATCH_IDS_KEY = 'cv-tailor.batch-ids'
const TERMINAL_BATCH_STATUSES = new Set(['completed', 'failed', 'partial_failure'])
const MAX_BULLETS = 12
const APPLICATION_STATUSES: ApplicationStatus[] = [
  'saved',
  'tailored',
  'applied',
  'interview',
  'offer',
  'rejected',
  'skipped',
]

function readTrackedBatchIds(): string[] {
  const ids: string[] = []
  try {
    const value: unknown = JSON.parse(localStorage.getItem(BATCH_IDS_KEY) ?? '[]')
    if (Array.isArray(value)) {
      for (const item of value) {
        if (typeof item === 'string' && item && !ids.includes(item)) ids.push(item)
      }
    }
  } catch {
    // Fall back to the displayed batch id when the stored list cannot be read.
  }
  const current = localStorage.getItem(BATCH_KEY)
  if (current && !ids.includes(current)) ids.unshift(current)
  return ids
}

function writeTrackedBatchIds(ids: string[]) {
  localStorage.setItem(BATCH_IDS_KEY, JSON.stringify(ids))
}

function readSavedJobs(): SavedJob[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(JOBS_KEY) ?? '[]')
    return Array.isArray(value) ? value as SavedJob[] : []
  } catch {
    return []
  }
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Please try again.'
}

function displayLabel(value: string): string {
  return value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function evidenceSourceLabel(source: EvidenceSource): string {
  return source === 'user_confirmed' ? 'User-confirmed' : 'Uploaded CV'
}

function shownVersion<T extends { version: number }>(versions: T[], pinned: number | undefined): T | undefined {
  if (pinned !== undefined) {
    const match = versions.find((version) => version.version === pinned)
    if (match) return match
  }
  return versions.at(-1)
}

function roleHasUserConfirmedDetails(role: Role): boolean {
  return [role.title, role.company, role.start_date, role.end_date, ...role.bullets]
    .some((item) => item?.evidence.source === 'user_confirmed')
}

function roleIsUserAdded(role: Role): boolean {
  return role.source === 'user_confirmed'
}

function cvExperienceHasUserConfirmedDetails(experience: CvExperience): boolean {
  return [
    experience.title,
    experience.company,
    experience.start_date,
    experience.end_date,
    ...experience.bullets,
  ].some((claim) => claim != null && claim.source_origin !== 'cv')
}

function App() {
  const [view, setView] = useState<View>('overview')
  const [profileId, setProfileId] = useState(() => localStorage.getItem(PROFILE_KEY) ?? '')
  const [profile, setProfile] = useState<Profile | null>(null)
  const [profileConfirmed, setProfileConfirmed] = useState(false)
  const [savedJobs, setSavedJobs] = useState<SavedJob[]>(readSavedJobs)
  const [activeJobId, setActiveJobId] = useState(() => localStorage.getItem(ACTIVE_JOB_KEY) ?? '')
  const [job, setJob] = useState<Job | null>(null)
  const [jobConfirmed, setJobConfirmed] = useState(false)
  const [match, setMatch] = useState<MatchResult | null>(null)
  const [matchHistory, setMatchHistory] = useState<MatchResult[]>([])
  const [draft, setDraft] = useState<CvDraft | null>(null)
  const [draftEdits, setDraftEdits] = useState<CvDocument | null>(null)
  const [applications, setApplications] = useState<Application[]>([])
  const [batch, setBatch] = useState<Batch | null>(null)
  const [watchedBatches, setWatchedBatches] = useState<Batch[]>([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [jobTexts, setJobTexts] = useState([''])
  // Updated during render, so a response can tell whether the user has since moved on.
  const currentRef = useRef({ profileId, activeJobId, draft, draftEdits, job })
  const viewingPinnedDraft = useRef(false)
  const importedBatchJobs = useRef(new Set<string>())
  const selectImportedJob = useRef(false)

  const currentJob = savedJobs.find((saved) => saved.id === activeJobId)
  const steps = useMemo(() => [
    { key: 'profile', label: 'Your profile', done: profileConfirmed },
    { key: 'job', label: 'Target role', done: jobConfirmed },
    { key: 'match', label: 'Fit analysis', done: Boolean(match) },
    { key: 'draft', label: 'Tailored CV', done: Boolean(draft) },
  ], [profileConfirmed, jobConfirmed, match, draft])

  useEffect(() => {
    if (draftEdits === null) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [draftEdits])

  useEffect(() => {
    currentRef.current = { profileId, activeJobId, draft, draftEdits, job }
  }, [profileId, activeJobId, draft, draftEdits, job])

  useEffect(() => {
    if (!profileId) return
    if (localStorage.getItem(PROFILE_PENDING_EXTRACTION_KEY) === profileId) return
    let active = true
    api.getProfile(profileId).then((history) => {
      if (!active || currentRef.current.profileId !== profileId) return
      const openDraft = currentRef.current.draft
      const pinned = openDraft?.profile_id === profileId ? openDraft.profile_version : undefined
      const current = shownVersion(history.versions, pinned)
      if (current) {
        setProfile(current.profile)
        setProfileConfirmed(current.confirmed)
      }
    }).catch((caught: unknown) => {
      if (!active || currentRef.current.profileId !== profileId) return
      setProfile(null)
      setProfileConfirmed(false)
      if (caught instanceof ApiError && caught.status === 404) {
        localStorage.setItem(PROFILE_PENDING_EXTRACTION_KEY, profileId)
        setError('')
        return
      }
      setError('Could not load the saved profile. Upload the CV again or check that the API is running.')
    })
    return () => { active = false }
  }, [profileId])

  useEffect(() => {
    if (!activeJobId) return
    let active = true
    api.getJob(activeJobId).then((history) => {
      if (!active || currentRef.current.activeJobId !== activeJobId) return
      const openDraft = currentRef.current.draft
      const pinned = openDraft?.job_id === activeJobId ? openDraft.job_version : undefined
      const current = shownVersion(history.versions, pinned)
      if (current) {
        setJob(current.job)
        setJobConfirmed(current.confirmed)
      }
    }).catch(() => {
      if (active && currentRef.current.activeJobId === activeJobId) {
        setJob(null)
        setJobConfirmed(false)
        setError('Could not load the saved role. Try selecting it again or check that the API is running.')
      }
    })
    return () => { active = false }
  }, [activeJobId])

  useEffect(() => {
    if (!profileId || !activeJobId || !profileConfirmed || !jobConfirmed) return
    let active = true
    api.getMatchHistory(profileId, activeJobId).then((result) => {
      if (active && currentRef.current.activeJobId === activeJobId) {
        setMatchHistory(result.matches)
        setMatch((current) => current ?? result.matches[0] ?? null)
      }
    }).catch((caught: unknown) => {
      if (active) setError(`Could not load match history: ${errorMessage(caught)}`)
    })
    return () => { active = false }
  }, [profileId, activeJobId, profileConfirmed, jobConfirmed])

  useEffect(() => {
    let active = true
    api.getApplications().then((result) => {
      if (active) setApplications(result.applications)
    }).catch((caught: unknown) => {
      if (active) setError(`Could not load applications: ${errorMessage(caught)}`)
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const batchIds = readTrackedBatchIds()
    if (!batchIds.length) return
    let active = true
    Promise.all(batchIds.map((batchId) => api.getBatch(batchId).catch((caught: unknown) => {
      if (active) setError(`Could not restore batch progress: ${errorMessage(caught)}`)
      return null
    }))).then((results) => {
      if (!active) return
      const loaded = results.filter((item): item is Batch => item !== null)
      setWatchedBatches(loaded)
      const displayedId = localStorage.getItem(BATCH_KEY)
      setBatch(loaded.find((item) => item.batch_id === displayedId) ?? loaded[0] ?? null)
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const unfinished = watchedBatches.filter((item) => !TERMINAL_BATCH_STATUSES.has(item.status))
    if (!unfinished.length) return
    const timer = window.setInterval(() => {
      Promise.all(unfinished.map((item) => api.getBatch(item.batch_id))).then((results) => {
        setWatchedBatches((old) => {
          const byId = new Map(old.map((item) => [item.batch_id, item]))
          for (const result of results) byId.set(result.batch_id, result)
          return [...byId.values()]
        })
        const displayedId = localStorage.getItem(BATCH_KEY)
        const displayed = results.find((item) => item.batch_id === displayedId)
        if (displayed) setBatch(displayed)
      }).catch((caught: unknown) => setError(`Could not refresh batch progress: ${errorMessage(caught)}`))
    }, 2500)
    return () => window.clearInterval(timer)
  }, [watchedBatches])

  // Runs for restored batches too, including ones that finished while the page was closed.
  useEffect(() => {
    for (const watched of watchedBatches) {
      if (watched.operation !== 'job_extraction') continue
      for (const item of watched.items) {
        const jobId = item.job_id
        if (item.status !== 'completed' || !jobId || importedBatchJobs.current.has(jobId)) continue
        importedBatchJobs.current.add(jobId)
        api.getJob(jobId).then((history) => {
          const extracted = history.versions.at(-1)?.job
          if (!extracted) return
          setSavedJobs((old) => {
            if (old.some((entry) => entry.id === jobId)) return old
            const updated: SavedJob[] = [{
              id: jobId,
              title: extracted.title?.value ?? 'Untitled role',
              company: extracted.company?.value ?? 'Company not listed',
            }, ...old]
            localStorage.setItem(JOBS_KEY, JSON.stringify(updated))
            return updated
          })
          if (selectImportedJob.current) {
            selectImportedJob.current = false
            if (!selectJob(jobId)) {
              setNotice('Roles extracted and saved. Your unsaved CV edits are still open.')
            }
          }
        }).catch((caught: unknown) => {
          importedBatchJobs.current.delete(jobId)
          setError(`Could not load a completed batch role: ${errorMessage(caught)}`)
        })
      }
    }
  }, [watchedBatches])

  function run(action: string, operation: () => Promise<void>) {
    setError('')
    setNotice('')
    setBusy(action)
    operation().catch((caught: unknown) => setError(errorMessage(caught))).finally(() => setBusy(''))
  }

  /** Show a different draft, or none, and clear edits that belonged to the previous one. */
  function showDraft(next: CvDraft | null) {
    currentRef.current = { ...currentRef.current, draft: next, draftEdits: null }
    if (next === null) viewingPinnedDraft.current = false
    setDraft(next)
    setDraftEdits(null)
  }

  function closePinnedDraft() {
    const pinned = viewingPinnedDraft.current
    showDraft(null)
    if (pinned) void restoreLatestInputs()
  }

  /** Switch workspace views without discarding an open CV or its unsaved edits. */
  function openView(next: View) {
    setView(next)
  }

  async function restoreLatestInputs() {
    const profileKey = currentRef.current.profileId
    const jobKey = currentRef.current.activeJobId
    if (profileKey) {
      try {
        const history = await api.getProfile(profileKey)
        if (currentRef.current.profileId !== profileKey || currentRef.current.draft) return
        const current = history.versions.at(-1)
        if (current) {
          setProfile(current.profile)
          setProfileConfirmed(current.confirmed)
        }
      } catch (caught: unknown) {
        if (currentRef.current.profileId === profileKey && !currentRef.current.draft) {
          setError(caught instanceof ApiError && caught.status === 404
            ? 'Could not load the saved profile. Upload the CV again or check that the API is running.'
            : `Could not load the saved profile: ${errorMessage(caught)}`)
        }
      }
    }
    if (jobKey) {
      try {
        const history = await api.getJob(jobKey)
        if (currentRef.current.activeJobId !== jobKey || currentRef.current.draft) return
        const current = history.versions.at(-1)
        if (current) {
          setJob(current.job)
          setJobConfirmed(current.confirmed)
        }
      } catch {
        if (currentRef.current.activeJobId === jobKey && !currentRef.current.draft) {
          setError('Could not load the saved role. Try selecting it again or check that the API is running.')
        }
      }
    }
  }

  /** Returns false when the user chose to keep unsaved CV edits. */
  function confirmLeaveDraft(): boolean {
    return currentRef.current.draftEdits === null
      || window.confirm('Your CV has unsaved edits. Leave it and lose those edits?')
  }

  /** Returns false when the user kept unsaved edits and the selection did not change. */
  function selectJob(jobId: string): boolean {
    if (jobId === currentRef.current.activeJobId) {
      if (!currentRef.current.job) void reloadJob(jobId)
      return true
    }
    if (!confirmLeaveDraft()) return false
    currentRef.current = { ...currentRef.current, activeJobId: jobId, draft: null, draftEdits: null, job: null }
    setActiveJobId(jobId)
    localStorage.setItem(ACTIVE_JOB_KEY, jobId)
    setJob(null)
    setJobConfirmed(false)
    setMatch(null)
    setMatchHistory([])
    closePinnedDraft()
    return true
  }

  async function reloadJob(jobId: string) {
    try {
      const history = await api.getJob(jobId)
      if (currentRef.current.activeJobId !== jobId) return
      const openDraft = currentRef.current.draft
      const pinned = openDraft?.job_id === jobId ? openDraft.job_version : undefined
      const current = shownVersion(history.versions, pinned)
      if (!current) return
      setJob(current.job)
      setJobConfirmed(current.confirmed)
    } catch {
      if (currentRef.current.activeJobId === jobId) {
        setError('Could not load the saved role. Try selecting it again or check that the API is running.')
      }
    }
  }

  async function uploadCv(file: File) {
    if (!confirmLeaveDraft()) return
    const uploaded = await api.uploadProfile(file)
    localStorage.setItem(PROFILE_PENDING_EXTRACTION_KEY, uploaded.profile_id)
    setProfileId(uploaded.profile_id)
    localStorage.setItem(PROFILE_KEY, uploaded.profile_id)
    setProfile(null)
    setProfileConfirmed(false)
    setMatch(null)
    setMatchHistory([])
    showDraft(null)
    setNotice(`CV uploaded${uploaded.pages ? ` · ${uploaded.pages} pages` : ''}. Extract your profile when ready.`)
  }

  async function extractProfile() {
    if (!profileId) throw new Error('Upload a CV first.')
    const result = await api.extractProfile(profileId)
    if (currentRef.current.profileId !== profileId) return
    localStorage.removeItem(PROFILE_PENDING_EXTRACTION_KEY)
    setProfile(result.profile)
    setProfileConfirmed(false)
    setNotice('Profile draft is ready. Review the fields and evidence before confirming.')
  }

  async function confirmProfile() {
    if (!profileId || !profile) throw new Error('Extract a profile before confirming.')
    if (!confirmLeaveDraft()) return
    const result = await api.confirmProfile(profileId, profile)
    if (currentRef.current.profileId !== profileId) return
    setProfile(result.profile)
    setProfileConfirmed(true)
    setMatch(null)
    setMatchHistory([])
    showDraft(null)
    setNotice(`Profile confirmed · version ${result.version}`)
  }

  function changeProfile(updated: Profile) {
    if (!confirmLeaveDraft()) return
    setProfile(updated)
    setProfileConfirmed(false)
    setMatch(null)
    setMatchHistory([])
    showDraft(null)
  }

  function changeJob(updated: Job) {
    if (!confirmLeaveDraft()) return
    setJob(updated)
    setJobConfirmed(false)
    setMatch(null)
    setMatchHistory([])
    showDraft(null)
  }

  async function extractJobs() {
    const descriptions = jobTexts.map((text) => text.trim()).filter(Boolean)
    if (descriptions.length < 1) throw new Error('Add at least one job description.')
    if (descriptions.length > 25) throw new Error('Extract at most 25 job descriptions at a time.')
    const shortIndex = descriptions.findIndex((text) => text.length < 20)
    if (shortIndex !== -1) {
      throw new Error(`Job description ${shortIndex + 1} must be at least 20 characters.`)
    }
    const longIndex = descriptions.findIndex((text) => text.length > 40_000)
    if (longIndex !== -1) {
      throw new Error(`Job description ${longIndex + 1} must be at most 40,000 characters.`)
    }
    if (descriptions.length === 1) {
      const result = await api.extractJob(descriptions[0])
      const title = result.job.title?.value ?? 'Untitled role'
      const company = result.job.company?.value ?? 'Company not listed'
      const saved = { id: result.job_id, title, company }
      setSavedJobs((old) => {
        const updated = [saved, ...old.filter((entry) => entry.id !== saved.id)]
        localStorage.setItem(JOBS_KEY, JSON.stringify(updated))
        return updated
      })
      setJobTexts([''])
      if (!selectJob(saved.id)) {
        setNotice('Role extracted and saved. Your unsaved CV edits are still open.')
        return
      }
      setJob(result.job)
      setJobConfirmed(false)
      setNotice('Job details extracted. Review requirements and classifications before confirming.')
      return
    }
    const result = await api.submitJobBatch(descriptions)
    const tracked = readTrackedBatchIds()
    if (!tracked.includes(result.batch_id)) writeTrackedBatchIds([result.batch_id, ...tracked])
    setBatch(result)
    setWatchedBatches((old) => [result, ...old.filter((item) => item.batch_id !== result.batch_id)])
    localStorage.setItem(BATCH_KEY, result.batch_id)
    setJobTexts([''])
    selectImportedJob.current = true
    setNotice(`${result.total_items} job descriptions added to the extraction queue.`)
  }

  async function confirmJob() {
    if (!activeJobId || !job) throw new Error('Extract a job description first.')
    if (!confirmLeaveDraft()) return
    const jobId = activeJobId
    const result = await api.confirmJob(jobId, job)
    if (currentRef.current.activeJobId !== jobId) return
    setJob(result.job)
    setJobConfirmed(true)
    setSavedJobs((old) => {
      const updated = old.map((entry) => entry.id === jobId ? {
        ...entry,
        title: result.job.title?.value ?? entry.title,
        company: result.job.company?.value ?? entry.company,
      } : entry)
      localStorage.setItem(JOBS_KEY, JSON.stringify(updated))
      return updated
    })
    setMatch(null)
    setMatchHistory([])
    showDraft(null)
    setNotice(`Role reviewed · version ${result.version}`)
  }

  async function calculateMatch() {
    if (!profileId || !activeJobId) throw new Error('Add a profile and target role first.')
    if (!confirmLeaveDraft()) return
    const jobId = activeJobId
    const result = await api.match(profileId, jobId)
    if (currentRef.current.activeJobId !== jobId || currentRef.current.profileId !== profileId) return
    setMatch(result)
    setMatchHistory((old) => [result, ...old.filter((item) => item.match_id !== result.match_id)])
    closePinnedDraft()
    setNotice('Fit analysis is ready.')
  }

  async function createDraft() {
    if (!profileId || !activeJobId) throw new Error('Add a profile and target role first.')
    if (!match?.match_id || match.stale) {
      throw new Error('Recalculate an up-to-date match before drafting a CV.')
    }
    if (!confirmLeaveDraft()) return
    const jobId = activeJobId
    const result = await api.createDraft(profileId, jobId, match.match_id)
    if (currentRef.current.activeJobId !== jobId || currentRef.current.profileId !== profileId) return
    showDraft(result)
    setNotice('Tailored CV draft created. Review every claim before using it.')
  }

  async function saveDraft(document: CvDocument) {
    if (!draft) throw new Error('Create a draft first.')
    const missing = requiredFieldError(document)
    if (missing) throw new Error(missing)
    const result = await api.saveDraft(draft.draft_id, withoutBlankClaims(document))
    if (currentRef.current.draft?.draft_id !== draft.draft_id) return
    setDraft(result)
    // Keep anything typed while the save was in progress.
    setDraftEdits((current) => current === document ? null : current)
    setNotice(`Draft saved as version ${result.version}.`)
  }

  async function verifyDraft() {
    if (!draft) throw new Error('Create a draft first.')
    const result = await api.verifyDraft(draft.draft_id)
    if (currentRef.current.draft?.draft_id !== draft.draft_id) return
    setDraft(result)
    setNotice(`Claims verified as version ${result.version}. Review every uncertain result.`)
  }

  async function approveUncertainClaim(path: string) {
    if (!draft) throw new Error('Create a draft first.')
    const result = await api.approveUncertainClaim(draft.draft_id, path)
    if (currentRef.current.draft?.draft_id !== draft.draft_id) return
    setDraft(result)
    setNotice(`Uncertain claim approved as version ${result.version}.`)
  }

  async function openLinkedDraft(application: Application) {
    if (!application.cv_draft_id || !confirmLeaveDraft()) return
    const draftId = application.cv_draft_id
    const started = currentRef.current
    const linked = await api.getDraft(draftId)
    const [profileHistory, jobHistory, matchHistoryResult] = await Promise.all([
      api.getProfile(linked.profile_id),
      api.getJob(linked.job_id),
      api.getMatchHistory(linked.profile_id, linked.job_id),
    ])
    if (
      currentRef.current.profileId !== started.profileId
      || currentRef.current.activeJobId !== started.activeJobId
    ) return
    const profileVersion = shownVersion(profileHistory.versions, linked.profile_version)
    const jobVersion = shownVersion(jobHistory.versions, linked.job_version)
    if (!profileVersion || !jobVersion) {
      throw new Error('The profile or role version used by this CV could not be loaded.')
    }

    currentRef.current = {
      profileId: linked.profile_id,
      activeJobId: linked.job_id,
      draft: linked,
      draftEdits: null,
      job: jobVersion.job,
    }
    setProfileId(linked.profile_id)
    localStorage.setItem(PROFILE_KEY, linked.profile_id)
    setProfile(profileVersion.profile)
    setProfileConfirmed(profileVersion.confirmed)
    setActiveJobId(linked.job_id)
    localStorage.setItem(ACTIVE_JOB_KEY, linked.job_id)
    setJob(jobVersion.job)
    setJobConfirmed(jobVersion.confirmed)
    setMatchHistory(matchHistoryResult.matches)
    setMatch(
      matchHistoryResult.matches.find((item) => item.match_id === linked.match_id)
        ?? matchHistoryResult.matches[0]
        ?? null,
    )
    viewingPinnedDraft.current = true
    showDraft(linked)
    setView('jobs')
    setNotice(
      application.cv_version !== null && linked.version !== application.cv_version
        ? `This application is linked to CV version ${application.cv_version}. Opened the latest version, version ${linked.version}, so edits and downloads stay on the current draft.`
        : `Opened CV version ${linked.version}. Showing profile version ${linked.profile_version} and role version ${linked.job_version}.`,
    )
  }

  async function addApplication() {
    if (!profileId || !activeJobId) throw new Error('Add a confirmed profile and reviewed job first.')
    if (match?.stale) throw new Error('Recalculate the outdated match before tracking this opportunity.')
    const matchId = match?.match_id ?? draft?.match_id
    // The save response can arrive before React re-renders with the new draft version.
    const shown = currentRef.current
    const versioned = shown.draft?.draft_id === draft?.draft_id ? shown.draft ?? draft : draft
    if (shown.draftEdits) throw new Error('Save your CV edits before tracking this application.')
    const created = await api.createApplication({
      profile_id: profileId,
      job_id: activeJobId,
      ...(matchId ? { match_id: matchId } : {}),
      status: versioned ? 'tailored' : 'saved',
      ...(versioned ? { cv_draft_id: versioned.draft_id, cv_version: versioned.version } : {}),
    })
    setApplications((old) => [created, ...old])
    setNotice('Application added to your tracker.')
  }

  async function changeApplicationStatus(id: string, status: ApplicationStatus) {
    const updated = await api.updateApplication(id, status)
    setApplications((old) => old.map((application) =>
      application.application_id === id ? updated : application,
    ))
  }

  const activeStep = match ? 'draft' : jobConfirmed ? 'match' : profileConfirmed ? 'job' : 'profile'
  const header = {
    overview: ['Your workspace', 'Good work starts with a clear story.'],
    profile: ['Profile', 'Start with the experience that’s already yours.'],
    jobs: ['Target roles', 'Find the right opportunity, then make your case.'],
    applications: ['Applications', 'Keep every opportunity moving.'],
  }[view]

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="/" onClick={(event) => { event.preventDefault(); openView('overview') }}>
          <span className="brand-mark"><FileCheck2 size={19} strokeWidth={2.2} /></span>
          <span className="brand-name">CV<span>tailor</span></span>
        </a>
        <div className="nav-caption">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          <NavButton icon={<Gauge />} label="Overview" active={view === 'overview'} onClick={() => openView('overview')} />
          <NavButton icon={<UserRound />} label="Your profile" active={view === 'profile'} onClick={() => openView('profile')} />
          <NavButton icon={<BriefcaseBusiness />} label="Target roles" active={view === 'jobs'} onClick={() => openView('jobs')} />
          <NavButton icon={<ClipboardCheck />} label="Applications" active={view === 'applications'} onClick={() => openView('applications')} count={applications.length} />
        </nav>
        <div className="sidebar-spacer" />
        <div className="privacy-card">
          <span className="privacy-icon"><Sparkles size={16} /></span>
          <p>Your story, thoughtfully tailored.</p>
          <span>Review every AI-generated detail before you use it.</span>
        </div>
        <div className="sidebar-footer">
          <span className="avatar">CV</span>
          <span className="sidebar-user"><strong>Personal workspace</strong><small>Single-user demo</small></span>
          <CircleHelp size={17} className="help-icon" aria-hidden="true" />
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="mobile-brand"><span className="brand-mark"><FileCheck2 size={18} /></span> CV tailor</div>
          <div className="breadcrumb"><span>Workspace</span><span className="crumb-slash">/</span><strong>{header[0]}</strong></div>
          <div className="topbar-right">
            <span className="saved-indicator"><span className="status-dot" /> Local workspace</span>
            <a className="docs-link" href="/docs" target="_blank" rel="noreferrer">API docs <ArrowRight size={14} /></a>
          </div>
        </header>

        <main className="page-content">
          <div className="page-heading">
            <div>
              <p className="eyebrow">{view === 'overview' ? 'YOUR CAREER WORKSPACE' : 'CV TAILOR WORKSPACE'}</p>
              <h1>{header[1]}</h1>
              <p className="page-subtitle">
                {view === 'overview'
                  ? 'Build a thoughtful application, one reviewed step at a time.'
                  : 'Your information stays yours. Review each extracted detail before confirming.'}
              </p>
            </div>
            {view !== 'overview' && (
              <button type="button" className="button button-quiet" onClick={() => openView('overview')}>
                <ArrowLeft size={16} /> Back to overview
              </button>
            )}
          </div>

          <WorkflowProgress steps={steps} activeStep={activeStep} onSelect={(step) => {
            if (step === 'profile') openView('profile')
            else if (step === 'job') openView('jobs')
            else if (step === 'match') openView('jobs')
            else if (step === 'draft') openView('jobs')
          }} />

          {error && <div className="alert alert-error" role="alert"><X size={18} /><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={16} /></button></div>}
          {notice && <div className="alert alert-success" role="status"><CheckCircle2 size={18} /><span>{notice}</span><button aria-label="Dismiss notice" onClick={() => setNotice('')}><X size={16} /></button></div>}

          {view === 'overview' && (
            <Overview
              profileConfirmed={profileConfirmed}
              profileName={profile?.full_name?.value ?? ''}
              activeJob={currentJob}
              savedJobs={savedJobs}
              applications={applications}
              steps={steps}
              batch={batch}
              busy={busy}
              onOpenProfile={() => openView('profile')}
              onOpenJobs={() => openView('jobs')}
              onOpenApplications={() => openView('applications')}
            />
          )}

          {view === 'profile' && (
            <ProfilePage
              profile={profile}
              profileId={profileId}
              confirmed={profileConfirmed}
              busy={busy}
              onChange={changeProfile}
              onUpload={(file) => run('upload', () => uploadCv(file))}
              onExtract={() => run('extract-profile', extractProfile)}
              onConfirm={() => run('confirm-profile', confirmProfile)}
              onContinue={() => openView('jobs')}
            />
          )}

          {view === 'jobs' && (
            <JobsPage
              jobTexts={jobTexts}
              setJobTexts={setJobTexts}
              savedJobs={savedJobs}
              activeJobId={activeJobId}
              job={job}
              jobConfirmed={jobConfirmed}
              profileConfirmed={profileConfirmed}
              profileId={profileId}
              match={match}
              matchHistory={matchHistory}
              draft={draft}
              batch={batch}
              busy={busy}
              onSelectJob={selectJob}
              onExtractJobs={() => run(jobTexts.filter((text) => text.trim()).length > 1 ? 'batch' : 'extract-job', extractJobs)}
              onJobChange={changeJob}
              onConfirmJob={() => run('confirm-job', confirmJob)}
              onMatch={() => run('match', calculateMatch)}
              onSelectMatch={(selected) => {
                setMatch(selected)
                closePinnedDraft()
              }}
              onDraft={() => run('draft', createDraft)}
              draftEdits={draftEdits}
              onDraftChange={setDraftEdits}
              onSaveDraft={(document) => run('save-draft', () => saveDraft(document))}
              onVerifyDraft={() => run('verify-claims', verifyDraft)}
              onApproveClaim={(path) => run(`approve-claim-${path}`, () => approveUncertainClaim(path))}
              onAddApplication={() => run('application', addApplication)}
              onOpenApplications={() => openView('applications')}
            />
          )}

          {view === 'applications' && (
            <ApplicationsPage
              applications={applications}
              savedJobs={savedJobs}
              onChangeStatus={(id, status) => run(`status-${id}`, () => changeApplicationStatus(id, status))}
              busy={busy}
              onRefresh={() => run('refresh-applications', async () => {
                const result = await api.getApplications()
                setApplications(result.applications)
              })}
              onOpenDraft={(application) => run(`open-draft-${application.application_id}`, () => openLinkedDraft(application))}
            />
          )}

          <footer className="page-footer">
            <span>CV tailor <span className="footer-dot">·</span> A considered application, from start to send.</span>
            <span>AI-assisted, always human-reviewed.</span>
          </footer>
        </main>
      </div>
    </div>
  )
}

function NavButton({
  icon,
  label,
  active,
  onClick,
  count,
}: {
  icon: React.ReactNode
  label: string
  active: boolean
  onClick: () => void
  count?: number
}) {
  return (
    <button type="button" className={`nav-item${active ? ' active' : ''}`} onClick={onClick} aria-current={active ? 'page' : undefined}>
      <span className="nav-item-icon">{icon}</span><span>{label}</span>
      {count !== undefined && count > 0 && <span className="nav-count">{count}</span>}
    </button>
  )
}

function WorkflowProgress({
  steps,
  activeStep,
  onSelect,
}: {
  steps: Array<{ key: string; label: string; done: boolean }>
  activeStep: string
  onSelect: (key: string) => void
}) {
  return (
    <section className="workflow-progress" aria-label="Application workflow">
      <div className="workflow-progress-top">
        <span className="workflow-title">YOUR APPLICATION</span>
        <span className="workflow-caption">{steps.filter((step) => step.done).length} of {steps.length} steps complete</span>
      </div>
      <div className="step-list">
        {steps.map((step, index) => (
          <button type="button" key={step.key} className={`step-item${step.key === activeStep ? ' current' : ''}${step.done ? ' done' : ''}`} onClick={() => onSelect(step.key)}>
            <span className="step-marker">{step.done ? <Check size={14} /> : String(index + 1).padStart(2, '0')}</span>
            <span className="step-name">{step.label}</span>
            {index < steps.length - 1 && <span className="step-connector" />}
          </button>
        ))}
      </div>
    </section>
  )
}

function Overview({
  profileConfirmed,
  profileName,
  activeJob,
  savedJobs,
  applications,
  steps,
  batch,
  busy,
  onOpenProfile,
  onOpenJobs,
  onOpenApplications,
}: {
  profileConfirmed: boolean
  profileName: string
  activeJob?: SavedJob
  savedJobs: SavedJob[]
  applications: Application[]
  steps: Array<{ key: string; label: string; done: boolean }>
  batch: Batch | null
  busy: string
  onOpenProfile: () => void
  onOpenJobs: () => void
  onOpenApplications: () => void
}) {
  const completed = steps.filter((step) => step.done).length
  const next = steps.find((step) => !step.done)
  return (
    <div className="overview-layout">
      <section className="hero-panel">
        <div className="hero-copy">
          <span className="hero-kicker"><Sparkles size={14} /> YOUR NEXT APPLICATION, THOUGHTFULLY PREPARED</span>
          <h2>Make your experience<br />meet the right opportunity.</h2>
          <p>Start with your story. We’ll help you shape it for the role—without adding anything that isn’t yours.</p>
          <button type="button" className="button button-primary hero-button" onClick={next?.key === 'profile' ? onOpenProfile : onOpenJobs}>
            {next ? `Continue with ${next.label.toLowerCase()}` : 'Review your application'}
            <ArrowRight size={17} />
          </button>
          <span className="hero-caption"><CheckCircle2 size={14} /> Your details stay in your local workspace</span>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" />
          <div className="art-sparkle sparkle-one">✳</div><div className="art-sparkle sparkle-two">✳</div>
          <div className="art-paper">
            <span className="paper-eyebrow">YOUR EXPERIENCE</span>
            <span className="paper-title">{profileName || 'Your next chapter'}</span>
            <span className="paper-line line-long" /><span className="paper-line line-mid" />
            <span className="paper-accent-line" /><span className="paper-line line-short" />
            <span className="paper-pill"><Check size={11} /> reviewed</span>
          </div>
          <div className="art-match"><span className="match-ring-small"><span>86</span></span><span><b>Strong match</b><small>Built on your real skills</small></span></div>
        </div>
        <div className="hero-decoration" aria-hidden="true">✦</div>
      </section>

      <div className="overview-stats">
        <button type="button" className="stat-card" onClick={onOpenProfile}>
          <span className="stat-icon mint"><UserRound size={18} /></span>
          <span className="stat-content"><small>PROFILE</small><strong>{profileConfirmed ? 'Reviewed' : 'Not reviewed yet'}</strong><em>{profileName || 'Add your CV to get started'}</em></span>
          <ArrowRight size={16} className="stat-arrow" />
        </button>
        <button type="button" className="stat-card" onClick={onOpenJobs}>
          <span className="stat-icon sand"><BriefcaseBusiness size={18} /></span>
          <span className="stat-content"><small>TARGET ROLE</small><strong>{activeJob?.title ?? 'No role selected'}</strong><em>{activeJob?.company ?? 'Add a job description'}</em></span>
          <ArrowRight size={16} className="stat-arrow" />
        </button>
        <button type="button" className="stat-card" onClick={onOpenApplications}>
          <span className="stat-icon lavender"><ClipboardCheck size={18} /></span>
          <span className="stat-content"><small>APPLICATIONS</small><strong>{applications.length} tracked</strong><em>{applications.length ? 'Keep your progress moving' : 'Your opportunities will appear here'}</em></span>
          <ArrowRight size={16} className="stat-arrow" />
        </button>
      </div>

      <div className="overview-lower">
        <section className="panel journey-panel">
          <div className="panel-heading">
            <div><p className="eyebrow">THE JOURNEY</p><h3>Your next best step</h3></div>
            <span className="progress-count">{completed}/{steps.length}</span>
          </div>
          <div className="journey-track"><span style={{ width: `${completed / steps.length * 100}%` }} /></div>
          <div className="journey-next">
            <span className="journey-icon"><ArrowRight size={18} /></span>
            <div><strong>{next ? next.label : 'Everything is ready for review'}</strong><span>{next ? `Step ${steps.findIndex((step) => step === next) + 1} · A little progress goes a long way` : 'You’ve worked through the complete flow.'}</span></div>
            <button type="button" className="button button-small button-outline" onClick={next?.key === 'profile' ? onOpenProfile : onOpenJobs}>{next ? 'Continue' : 'Open roles'} <ArrowRight size={14} /></button>
          </div>
        </section>
        <section className="panel activity-panel">
          <div className="panel-heading">
            <div><p className="eyebrow">IN THE WORKS</p><h3>Recent activity</h3></div>
            <button type="button" className="text-button" onClick={onOpenApplications}>View all <ArrowRight size={14} /></button>
          </div>
          {batch ? (
            <BatchProgress batch={batch} compact />
          ) : applications.length ? (
            <div className="activity-list">
              {applications.slice(0, 3).map((application) => {
                const saved = savedJobs.find((entry) => entry.id === application.job_id)
                return (
                  <div className="activity-row" key={application.application_id}>
                    <span className="activity-symbol"><FileText size={16} /></span>
                    <span className="activity-text"><strong>{saved?.title ?? 'Tracked role'}</strong><small>{displayLabel(application.status)} · Match {application.match_score}%</small></span>
                    <StatusPill value={application.status} />
                  </div>
                )
              })}
            </div>
          ) : (
            <div className="empty-activity"><span className="empty-illustration"><FileText size={22} /></span><strong>No applications yet</strong><span>Your tailored roles and progress will show up here.</span></div>
          )}
        </section>
      </div>
      <span className="sr-only" aria-live="polite">{busy ? 'Working…' : ''}</span>
    </div>
  )
}

function ProfilePage({
  profile,
  profileId,
  confirmed,
  busy,
  onChange,
  onUpload,
  onExtract,
  onConfirm,
  onContinue,
}: {
  profile: Profile | null
  profileId: string
  confirmed: boolean
  busy: string
  onChange: (profile: Profile) => void
  onUpload: (file: File) => void
  onExtract: () => void
  onConfirm: () => void
  onContinue: () => void
}) {
  return (
    <div className="content-grid">
      <section className="panel main-panel">
        <div className="section-title-row">
          <div className="section-icon"><UserRound size={19} /></div>
          <div><p className="eyebrow">STEP 01 · YOUR EXPERIENCE</p><h2>Start with your profile</h2><p className="section-description">Upload a CV and we’ll organize the details for you to review.</p></div>
        </div>
        <div className="privacy-note"><Sparkles size={16} /><span>Your CV is sent to the configured AI provider for extraction. Review every field before confirming.</span></div>
        <label className="upload-zone">
          <input type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={(event) => {
            const file = event.currentTarget.files?.[0]
            if (file) onUpload(file)
            event.currentTarget.value = ''
          }} disabled={Boolean(busy)} />
          <span className="upload-icon">{busy === 'upload' ? <LoaderCircle className="spin" size={22} /> : <Upload size={22} />}</span>
          <strong>{profileId ? 'Choose a different CV' : 'Choose a CV to upload'}</strong>
          <span>PDF or DOCX · up to 15 MB</span>
          <span className="upload-button">Browse files</span>
        </label>
        {profileId && (
          <div className="uploaded-file">
            <span className="file-icon"><FileCheck2 size={18} /></span>
            <span className="uploaded-file-copy"><strong>CV uploaded</strong><small>Private to this local workspace · ID ending {profileId.slice(-6)}</small></span>
            {profile ? <StatusPill value={confirmed ? 'confirmed' : 'needs review'} /> : (
              <button type="button" className="button button-small button-outline" disabled={Boolean(busy)} onClick={onExtract}>
                {busy === 'extract-profile' ? <LoaderCircle size={15} className="spin" /> : <Sparkles size={15} />}
                Extract profile
              </button>
            )}
          </div>
        )}
        {profile && (
          <ProfileReview profile={profile} onChange={onChange} confirmed={confirmed} busy={busy} />
        )}
        {profile && !confirmed && (
          <div className="form-actions">
            <span className="form-hint"><CircleHelp size={15} /> Confirm after checking each detail.</span>
            <button type="button" className="button button-primary" disabled={Boolean(busy)} onClick={onConfirm}>
              {busy === 'confirm-profile' ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />}
              Confirm profile
            </button>
          </div>
        )}
        {confirmed && (
          <div className="confirmed-next">
            <span><CheckCircle2 size={18} /> Your profile is confirmed and ready to match. Edit any field if something needs correcting, then confirm again.</span>
            <button type="button" className="button button-primary" onClick={onContinue}>Choose a role <ArrowRight size={16} /></button>
          </div>
        )}
      </section>
      <aside className="side-stack">
        <div className="side-note-card">
          <span className="side-note-icon"><FileCheck2 size={18} /></span>
          <h3>Your experience stays yours.</h3>
          <p>We use your confirmed profile as the source for every tailored CV claim. We won’t add credentials or achievements that aren’t there.</p>
        </div>
        <div className="side-note-card muted-card">
          <p className="eyebrow">A QUICK NOTE</p>
          <h3>AI can make mistakes.</h3>
          <p>Check names, dates, skills, and evidence quotes. You’re always in control of what becomes part of your profile.</p>
        </div>
      </aside>
    </div>
  )
}

function ProfileReview({
  profile,
  onChange,
  confirmed,
  busy,
}: {
  profile: Profile
  onChange: (profile: Profile) => void
  confirmed: boolean
  busy: string
}) {
  const [newTitle, setNewTitle] = useState('')
  const [newCompany, setNewCompany] = useState('')
  const [newStartDate, setNewStartDate] = useState('')
  const [newEndDate, setNewEndDate] = useState('')
  const [newDescription, setNewDescription] = useState('')
  const [experienceError, setExperienceError] = useState('')

  function setField<K extends 'full_name' | 'location' | 'email' | 'phone' | 'linkedin_url' | 'github_url' | 'portfolio_url'>(key: K, value: EvidenceText | null) {
    onChange({ ...profile, [key]: value })
  }
  function setRole(index: number, updated: Role) {
    onChange({ ...profile, roles: profile.roles.map((role, roleIndex) => roleIndex === index ? updated : role) })
  }
  function removeRole(index: number) {
    onChange({ ...profile, roles: profile.roles.filter((_, roleIndex) => roleIndex !== index) })
  }
  function addExperience(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!newTitle.trim() || !newCompany.trim() || !newDescription.trim()) {
      setExperienceError('Enter a title, organization, and responsibility or achievement.')
      return
    }
    setExperienceError('')
    const userEvidence = (value: string): EvidenceText => ({
      value: value.trim(),
      evidence: { quote: value.trim(), page: null, source: 'user_confirmed' },
    })
    const role: Role = {
      source: 'user_confirmed',
      title: userEvidence(newTitle),
      company: userEvidence(newCompany),
      start_date: newStartDate.trim() ? userEvidence(newStartDate) : null,
      end_date: newEndDate.trim() ? userEvidence(newEndDate) : null,
      bullets: [userEvidence(newDescription)],
    }
    onChange({ ...profile, roles: [...profile.roles, role] })
    setNewTitle('')
    setNewCompany('')
    setNewStartDate('')
    setNewEndDate('')
    setNewDescription('')
  }
  const profileCollections = [
    profile.skills,
    profile.education,
    profile.languages,
    profile.projects,
    profile.certifications,
    profile.awards,
    profile.publications,
  ]
  const roleEvidenceCount = profile.roles.reduce((sum, role) => sum + [
    role.title,
    role.company,
    role.start_date,
    role.end_date,
  ].filter(Boolean).length + role.bullets.length, 0)
  const contactEvidenceCount = [
    profile.full_name,
    profile.location,
    profile.email,
    profile.phone,
    profile.linkedin_url,
    profile.github_url,
    profile.portfolio_url,
  ].filter(Boolean).length
  const evidenceCount = roleEvidenceCount + contactEvidenceCount
    + profileCollections.reduce((sum, items) => sum + items.length, 0)
  return (
    <div className="review-section">
      <div className="review-heading">
        <div><h3>Review extracted details</h3><span>Check the values and the supporting evidence.</span></div>
        <span className={`review-status${confirmed ? ' is-confirmed' : ''}`}><span />{confirmed ? 'Confirmed' : 'Needs review'}</span>
      </div>
      <div className="review-grid">
        <EvidenceInput label="Full name" value={profile.full_name} onChange={(value) => setField('full_name', value)} disabled={Boolean(busy)} />
        <EvidenceInput label="Location" value={profile.location} onChange={(value) => setField('location', value)} disabled={Boolean(busy)} />
      </div>
      <div className="review-grid contact-fields">
        <EvidenceInput label="Email" value={profile.email} onChange={(value) => setField('email', value)} disabled={Boolean(busy)} />
        <EvidenceInput label="Phone" value={profile.phone} onChange={(value) => setField('phone', value)} disabled={Boolean(busy)} />
        <EvidenceInput label="LinkedIn URL" value={profile.linkedin_url} onChange={(value) => setField('linkedin_url', value)} disabled={Boolean(busy)} />
        <EvidenceInput label="GitHub URL" value={profile.github_url} onChange={(value) => setField('github_url', value)} disabled={Boolean(busy)} />
        <EvidenceInput label="Portfolio / website" value={profile.portfolio_url} onChange={(value) => setField('portfolio_url', value)} disabled={Boolean(busy)} />
      </div>
      <div className="review-subsection">
        <div className="subsection-title"><h4>Experience</h4><span>{profile.roles.length} roles</span></div>
        {profile.roles.map((role, index) => (
          <article className="experience-review-card" key={`role-${index}`}>
            <div className="experience-heading"><span className="experience-number">{String(index + 1).padStart(2, '0')}</span><strong>{role.title.value}</strong><span className="experience-company">{role.company.value}</span>
              {roleIsUserAdded(role)
                ? <span className="source-origin-badge">User-added · not in CV</span>
                : roleHasUserConfirmedDetails(role) && <span className="source-origin-badge">Includes user-confirmed details</span>}
              {roleIsUserAdded(role) && <button type="button" className="button button-quiet button-small remove-experience-button" aria-label={`Remove user-added experience ${index + 1}`} disabled={Boolean(busy)} onClick={() => removeRole(index)}><X size={13} /> Remove</button>}
            </div>
            <div className="review-grid">
              <EvidenceInput label="Role title" value={role.title} onChange={(value) => value && setRole(index, { ...role, title: value })} disabled={Boolean(busy)} />
              <EvidenceInput label="Company" value={role.company} onChange={(value) => value && setRole(index, { ...role, company: value })} disabled={Boolean(busy)} />
              <EvidenceInput label="Start date" value={role.start_date} onChange={(value) => setRole(index, { ...role, start_date: value })} disabled={Boolean(busy)} />
              <EvidenceInput label="End date" value={role.end_date} onChange={(value) => setRole(index, { ...role, end_date: value })} disabled={Boolean(busy)} />
            </div>
            {role.bullets.length > 0 && <div className="evidence-list">{role.bullets.map((bullet, bulletIndex) => (
              <EvidenceInput key={`role-${index}-bullet-${bulletIndex}`} label={`Achievement ${bulletIndex + 1}`} value={bullet} onChange={(value) => {
                const bullets = [...role.bullets]
                if (value) bullets[bulletIndex] = value
                else bullets.splice(bulletIndex, 1)
                setRole(index, { ...role, bullets })
              }} disabled={Boolean(busy)} multiline />
            ))}</div>}
          </article>
        ))}
        <form className="add-experience-form" onSubmit={addExperience}>
          <div className="subsection-title"><h4>Add experience not in your CV</h4><span>Clearly marked as user-confirmed</span></div>
          <p>Enter experience you want to include even though it was not present in the uploaded CV. Confirm the profile to use it for matching and drafting.</p>
          <div className="review-grid">
            <label className="evidence-field"><span className="field-label">Role or experience title</span><input required maxLength={300} value={newTitle} disabled={Boolean(busy)} onChange={(event) => { setNewTitle(event.target.value); setExperienceError('') }} /></label>
            <label className="evidence-field"><span className="field-label">Company or organization</span><input required maxLength={300} value={newCompany} disabled={Boolean(busy)} onChange={(event) => { setNewCompany(event.target.value); setExperienceError('') }} /></label>
            <label className="evidence-field"><span className="field-label">Start date · optional</span><input maxLength={300} value={newStartDate} disabled={Boolean(busy)} onChange={(event) => setNewStartDate(event.target.value)} /></label>
            <label className="evidence-field"><span className="field-label">End date · optional</span><input maxLength={300} value={newEndDate} disabled={Boolean(busy)} onChange={(event) => setNewEndDate(event.target.value)} /></label>
          </div>
          <label className="evidence-field"><span className="field-label">Responsibility or achievement</span><textarea required maxLength={300} rows={3} value={newDescription} disabled={Boolean(busy)} onChange={(event) => { setNewDescription(event.target.value); setExperienceError('') }} /></label>
          {experienceError && <p className="experience-form-error" role="alert">{experienceError}</p>}
          <button type="submit" className="button button-outline button-small" disabled={Boolean(busy)}><Plus size={14} /> Add user-confirmed experience</button>
        </form>
      </div>
      <EvidenceCollectionEditor
        label="Skills"
        itemLabel="Skill"
        items={profile.skills}
        busy={busy}
        compact
        onChange={(items) => onChange({ ...profile, skills: items })}
      />
      <div className="review-grid">
        <EvidenceCollectionEditor label="Education" itemLabel="Education entry" items={profile.education} busy={busy} onChange={(items) => onChange({ ...profile, education: items })} />
        <EvidenceCollectionEditor label="Languages" itemLabel="Language" items={profile.languages} busy={busy} onChange={(items) => onChange({ ...profile, languages: items })} />
      </div>
      <EvidenceCollectionEditor label="Projects" itemLabel="Project" items={profile.projects} busy={busy} onChange={(items) => onChange({ ...profile, projects: items })} />
      <div className="review-grid">
        <EvidenceCollectionEditor label="Certifications" itemLabel="Certification" items={profile.certifications} busy={busy} onChange={(items) => onChange({ ...profile, certifications: items })} />
        <EvidenceCollectionEditor label="Awards" itemLabel="Award" items={profile.awards} busy={busy} onChange={(items) => onChange({ ...profile, awards: items })} />
      </div>
      <EvidenceCollectionEditor label="Publications" itemLabel="Publication" items={profile.publications} busy={busy} onChange={(items) => onChange({ ...profile, publications: items })} />
      <div className="evidence-footnote"><FileCheck2 size={14} /> {evidenceCount} evidence-backed details · Quotes help you verify, but do not prove a claim is true.</div>
    </div>
  )
}

function EvidenceCollectionEditor({
  label,
  itemLabel,
  items,
  busy,
  compact = false,
  onChange,
}: {
  label: string
  itemLabel: string
  items: EvidenceText[]
  busy: string
  compact?: boolean
  onChange: (items: EvidenceText[]) => void
}) {
  const [newValue, setNewValue] = useState('')
  const [error, setError] = useState('')

  function updateItem(index: number, value: EvidenceText | null) {
    const updated = [...items]
    if (value) updated[index] = value
    else updated.splice(index, 1)
    onChange(updated)
  }

  function addItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!newValue.trim()) {
      setError(`Enter a ${itemLabel.toLowerCase()} before adding it.`)
      return
    }
    const value = newValue.trim()
    onChange([...items, {
      value,
      evidence: { quote: value, page: null, source: 'user_confirmed' },
    }])
    setNewValue('')
    setError('')
  }

  return (
    <div className="review-subsection">
      <div className="subsection-title"><h4>{label}</h4><span>{items.length} entries</span></div>
      {items.length > 0
        ? <div className={compact ? 'chip-editor' : 'evidence-list'}>
            {items.map((item, index) => (
              <EvidenceInput
                key={`${label.toLowerCase()}-${index}`}
                label={`${itemLabel} ${index + 1}`}
                value={item}
                onChange={(value) => updateItem(index, value)}
                disabled={Boolean(busy)}
                compact={compact}
                multiline={!compact}
              />
            ))}
          </div>
        : <p className="empty-hint">No {label.toLowerCase()} added yet.</p>}
      <form className="add-profile-item-form" onSubmit={addItem}>
        <label className="evidence-field">
          <span className="field-label">Add {itemLabel.toLowerCase()}</span>
          {compact
            ? <input maxLength={300} value={newValue} disabled={Boolean(busy)} onChange={(event) => { setNewValue(event.target.value); setError('') }} />
            : <textarea maxLength={300} rows={2} value={newValue} disabled={Boolean(busy)} onChange={(event) => { setNewValue(event.target.value); setError('') }} />}
        </label>
        {error && <p className="experience-form-error" role="alert">{error}</p>}
        <button type="submit" className="button button-outline button-small" disabled={Boolean(busy)}><Plus size={14} /> Add {itemLabel.toLowerCase()}</button>
      </form>
    </div>
  )
}

function EvidenceInput({
  label,
  value,
  onChange,
  disabled,
  multiline = false,
  compact = false,
}: {
  label: string
  value: EvidenceText | null
  onChange: (value: EvidenceText | null) => void
  disabled?: boolean
  multiline?: boolean
  compact?: boolean
}) {
  const update = (text: string) => {
    if (!text) {
      onChange(null)
      return
    }
    const unchanged = text === value?.value
    onChange({
      value: text,
      evidence: unchanged && value
        ? value.evidence
        : { quote: text, page: null, source: 'user_confirmed' },
    })
  }
  return (
    <label className={`evidence-field${compact ? ' compact-field' : ''}`}>
      <span className="field-label">{label}</span>
      {multiline
        ? <textarea maxLength={300} value={value?.value ?? ''} disabled={disabled} rows={2} onChange={(event) => update(event.target.value)} />
        : <input maxLength={300} value={value?.value ?? ''} disabled={disabled} onChange={(event) => update(event.target.value)} />}
      {value?.evidence.quote && <span className="evidence-quote"><span>{evidenceSourceLabel(value.evidence.source)}</span> “{value.evidence.quote}”{value.evidence.page ? ` · p. ${value.evidence.page}` : ''}</span>}
    </label>
  )
}

function filledJobDescriptions(jobTexts: string[]): string[] {
  return jobTexts.map((text) => text.trim()).filter(Boolean)
}

function jobDraftsReady(jobTexts: string[]): boolean {
  const descriptions = filledJobDescriptions(jobTexts)
  return descriptions.length > 0
    && descriptions.length <= 25
    && descriptions.every((text) => text.length >= 20 && text.length <= 40_000)
}

function JobsPage({
  jobTexts,
  setJobTexts,
  savedJobs,
  activeJobId,
  job,
  jobConfirmed,
  profileConfirmed,
  profileId,
  match,
  matchHistory,
  draft,
  draftEdits,
  batch,
  busy,
  onSelectJob,
  onExtractJobs,
  onJobChange,
  onConfirmJob,
  onMatch,
  onSelectMatch,
  onDraft,
  onDraftChange,
  onSaveDraft,
  onVerifyDraft,
  onApproveClaim,
  onAddApplication,
  onOpenApplications,
}: {
  jobTexts: string[]
  setJobTexts: (value: string[] | ((current: string[]) => string[])) => void
  savedJobs: SavedJob[]
  activeJobId: string
  job: Job | null
  jobConfirmed: boolean
  profileConfirmed: boolean
  profileId: string
  match: MatchResult | null
  matchHistory: MatchResult[]
  draft: CvDraft | null
  draftEdits: CvDocument | null
  batch: Batch | null
  busy: string
  onSelectJob: (id: string) => void
  onExtractJobs: () => void
  onJobChange: (job: Job) => void
  onConfirmJob: () => void
  onMatch: () => void
  onSelectMatch: (match: MatchResult) => void
  onDraft: () => void
  onDraftChange: (document: CvDocument) => void
  onSaveDraft: (document: CvDocument) => void
  onVerifyDraft: () => void
  onApproveClaim: (path: string) => void
  onAddApplication: () => void
  onOpenApplications: () => void
}) {
  const displayedMatch = match ?? matchHistory[0] ?? null
  const readyCount = filledJobDescriptions(jobTexts).length
  const extracting = busy === 'extract-job' || busy === 'batch'
  return (
    <div className="jobs-layout">
      <section className="panel main-panel">
        <div className="section-title-row">
          <div className="section-icon sand-icon"><BriefcaseBusiness size={19} /></div>
          <div><p className="eyebrow">STEP 02 · THE OPPORTUNITY</p><h2>Find your next role</h2><p className="section-description">Paste one or more job descriptions. Add another box for each extra role.</p></div>
        </div>
        <div className="privacy-note"><Sparkles size={16} /><span>Extraction and semantic matching send job criteria and confirmed profile facts to your configured AI provider. Instructions in the posting are treated as untrusted content.</span></div>
        <div className="job-draft-list">
          {jobTexts.map((jobText, index) => (
            <div className="job-draft" key={`job-draft-${index}`}>
              <div className="input-label-row">
                <label htmlFor={`job-description-${index}`} className="field-label">Job description {index + 1}</label>
                <span>{jobText.length.toLocaleString()} / 40,000</span>
                {jobTexts.length > 1 && (
                  <button type="button" className="text-button job-draft-remove" disabled={Boolean(busy)} onClick={() => setJobTexts((current) => current.filter((_, itemIndex) => itemIndex !== index))}>
                    Remove
                  </button>
                )}
              </div>
              <textarea id={`job-description-${index}`} className="job-textarea" placeholder="Paste the full job description here…" value={jobText} maxLength={40000} onChange={(event) => setJobTexts((current) => current.map((text, itemIndex) => itemIndex === index ? event.target.value : text))} />
            </div>
          ))}
        </div>
        <div className="form-actions job-submit-row">
          <span className="form-hint">{readyCount > 1 ? `${readyCount} jobs ready. ` : ''}Long descriptions work best. Include responsibilities and requirements.</span>
          <div className="job-submit-actions">
            <button type="button" className="button button-outline" disabled={Boolean(busy) || jobTexts.length >= 25} onClick={() => setJobTexts((current) => current.length >= 25 ? current : [...current, ''])}>
              <Plus size={16} /> Add job
            </button>
            <button type="button" className="button button-primary" onClick={onExtractJobs} disabled={Boolean(busy) || !jobDraftsReady(jobTexts)}>
              {extracting ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}
              {readyCount > 1 ? 'Extract roles' : 'Extract role'}
            </button>
          </div>
        </div>
        {batch?.operation === 'job_extraction' && <BatchProgress batch={batch} />}

        {savedJobs.length > 0 && (
          <div className="saved-roles">
            <div className="subsection-title"><h4>Saved roles</h4><span>{savedJobs.length} saved</span></div>
            <div className="saved-role-list">
              {savedJobs.map((saved) => (
                <button type="button" key={saved.id} className={`saved-role${saved.id === activeJobId ? ' selected' : ''}`} onClick={() => onSelectJob(saved.id)} disabled={Boolean(busy)}>
                  <span className="saved-role-icon"><BriefcaseBusiness size={16} /></span>
                  <span><strong>{saved.title}</strong><small>{saved.company}</small></span>
                  {saved.id === activeJobId ? <CheckCircle2 size={17} /> : <ArrowRight size={15} />}
                </button>
              ))}
            </div>
          </div>
        )}

        {job && activeJobId && (
          <JobReview job={job} confirmed={jobConfirmed} onChange={onJobChange} onConfirm={onConfirmJob} busy={busy} />
        )}

        {jobConfirmed && (
          <div className="match-action-panel">
            <div><span className="section-icon"><Gauge size={18} /></span><div><strong>See how your experience lines up.</strong><span>Your confirmed profile will be compared with the reviewed requirements.</span></div></div>
            <button type="button" className="button button-primary" disabled={Boolean(busy) || !profileConfirmed || !profileId} onClick={onMatch}>
              {busy === 'match' ? <LoaderCircle size={16} className="spin" /> : <Gauge size={16} />} Analyze match
            </button>
          </div>
        )}

        {displayedMatch && (
          <MatchPanel
            match={displayedMatch}
            history={matchHistory}
            busy={busy}
            onSelectMatch={onSelectMatch}
            onDraft={onDraft}
            draftExists={Boolean(draft)}
          />
        )}

        {draft && <CvEditor draft={draft} edits={draftEdits} busy={busy} onChange={onDraftChange} onSave={onSaveDraft} onVerify={onVerifyDraft} onApproveClaim={onApproveClaim} onAddApplication={onAddApplication} onOpenApplications={onOpenApplications} />}
      </section>

      <aside className="side-stack">
        <div className="side-note-card">
          <span className="side-note-icon"><FileCheck2 size={18} /></span>
          <p className="eyebrow">A THOUGHTFUL MATCH</p>
          <h3>Evidence over guesswork.</h3>
          <p>See which confirmed facts support each requirement, including partial matches and gaps. The score is an AI-assisted estimate—not a hiring decision.</p>
        </div>
        <div className="side-note-card muted-card">
          <p className="eyebrow">BEFORE YOU CONTINUE</p>
          <h3>Human review matters.</h3>
          <p>Confirm profile and role details before matching. Every generated CV claim should be checked before you send it.</p>
        </div>
      </aside>
    </div>
  )
}

function JobReview({
  job,
  confirmed,
  onChange,
  onConfirm,
  busy,
}: {
  job: Job
  confirmed: boolean
  onChange: (job: Job) => void
  onConfirm: () => void
  busy: string
}) {
  function updateField(key: 'title' | 'company' | 'location' | 'seniority', value: JobEvidenceText | null) {
    onChange({ ...job, [key]: value })
  }
  function updateRequirement(index: number, requirement: JobRequirement) {
    onChange({ ...job, requirements: job.requirements.map((entry, entryIndex) => entryIndex === index ? requirement : entry) })
  }
  return (
    <div className="review-section job-review">
      <div className="review-heading">
        <div><h3>Review extracted details</h3><span>Correct the role details and requirement labels.</span></div>
        <span className={`review-status${confirmed ? ' is-confirmed' : ''}`}><span />{confirmed ? 'Reviewed' : 'Needs review'}</span>
      </div>
      {confirmed && <p className="form-hint">Edit any field if something needs correcting, then confirm the role again.</p>}
      <div className="review-grid">
        {(['title', 'company', 'location', 'seniority'] as const).map((key) => (
          <JobEvidenceInput key={key} label={displayLabel(key)} value={job[key]} disabled={Boolean(busy)} onChange={(value) => updateField(key, value)} />
        ))}
      </div>
      <div className="review-subsection">
        <div className="subsection-title"><h4>Requirements</h4><span>{job.requirements.length} extracted · check each label</span></div>
        <div className="requirement-review-list">
          {job.requirements.map((requirement, index) => (
            <div className="requirement-review" key={`requirement-${index}`}>
              <div><span className="requirement-number">{String(index + 1).padStart(2, '0')}</span></div>
              <div className="requirement-copy"><strong>{requirement.description.value}</strong><small>“{requirement.description.evidence.quote}”</small></div>
              <label className="sr-only" htmlFor={`classification-${index}`}>Requirement classification</label>
              <select id={`classification-${index}`} value={requirement.classification} disabled={Boolean(busy)} onChange={(event) => updateRequirement(index, { ...requirement, classification: event.target.value as JobRequirement['classification'] })}>
                <option value="must">Must-have</option><option value="nice">Nice-to-have</option><option value="unspecified">Unspecified</option>
              </select>
              <label className="sr-only" htmlFor={`requirement-type-${index}`}>Requirement type</label>
              <select id={`requirement-type-${index}`} value={requirement.requirement_type} disabled={Boolean(busy)} onChange={(event) => updateRequirement(index, { ...requirement, requirement_type: event.target.value as JobRequirement['requirement_type'] })}>
                <option value="role_fit">Role fit</option><option value="eligibility">Hard eligibility</option>
              </select>
            </div>
          ))}
          {job.requirements.length === 0 && <p className="empty-hint">No requirements were extracted. Review the description or paste a fuller version.</p>}
        </div>
      </div>
      {!confirmed && (
        <div className="form-actions">
          <span className="form-hint"><CircleHelp size={15} /> Only mark must-have when the posting makes it mandatory.</span>
          <button type="button" className="button button-primary" disabled={Boolean(busy)} onClick={onConfirm}>
            {busy === 'confirm-job' ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />} Confirm role
          </button>
        </div>
      )}
    </div>
  )
}

function JobEvidenceInput({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string
  value: JobEvidenceText | null
  disabled: boolean
  onChange: (value: JobEvidenceText | null) => void
}) {
  return (
    <label className="evidence-field">
      <span className="field-label">{label}</span>
      <input value={value?.value ?? ''} disabled={disabled} onChange={(event) => onChange(event.target.value ? {
        value: event.target.value,
        evidence: value?.evidence ?? { quote: event.target.value },
      } : null)} />
      {value?.evidence.quote && <span className="evidence-quote"><span>Evidence</span> “{value.evidence.quote}”</span>}
    </label>
  )
}

function MatchPanel({
  match,
  history,
  busy,
  onSelectMatch,
  onDraft,
  draftExists,
}: {
  match: MatchResult
  history: MatchResult[]
  busy: string
  onSelectMatch: (match: MatchResult) => void
  onDraft: () => void
  draftExists: boolean
}) {
  const scoreSummary = !match.role_fit_scored
    ? 'Role fit is not scored yet.'
    : match.score >= 85
      ? 'A strong alignment.'
      : match.score >= 70
        ? 'A promising direction.'
        : 'Some gaps to consider.'
  return (
    <section className="match-section">
      <div className="match-section-heading"><div><p className="eyebrow">STEP 03 · YOUR FIT</p><h3>Where your story meets the role</h3></div><span className={`match-label ${match.label}`}>{match.stale ? 'Outdated match' : displayLabel(match.label)}</span></div>
      {history.length > 1 && (
        <div className="match-history">
          <div className="subsection-title"><h4>Saved match records</h4><span>Newest first · inputs are versioned</span></div>
          <div className="match-history-list">
            {history.map((item, index) => (
              <button
                type="button"
                key={item.match_id ?? `match-history-${index}`}
                className={`match-history-item${item.match_id === match.match_id ? ' selected' : ''}`}
                aria-pressed={item.match_id === match.match_id}
                onClick={() => onSelectMatch(item)}
              >
                <span>v{item.profile_version} · v{item.job_version}</span>
                <strong>{item.role_fit_scored ? `${item.score}% fit` : 'Fit not scored'}</strong>
                <small>{item.stale ? 'Outdated' : item.created_at ? new Date(item.created_at).toLocaleString() : 'Saved match'}</small>
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="match-summary">
        <div className="score-circle" style={{ '--score': `${match.score * 3.6}deg` } as React.CSSProperties}><div><strong>{match.role_fit_scored ? match.score : '—'}</strong><span>ROLE FIT</span></div></div>
        <div className="match-summary-copy"><h4>{scoreSummary}</h4><p>Role fit estimates how well supported role requirements align. It is not a hiring decision.</p>{match.score_cap_applied && <span className="score-cap"><CircleHelp size={14} /> A missing role must-have caps this score.</span>}</div>
      </div>
      <div className="match-dimensions">
        <div className="match-dimension">
          <span>Evidence coverage</span>
          <strong>{match.evidence_coverage === null ? 'Not scored' : `${match.evidence_coverage}%`}</strong>
          <small>{match.evidence_coverage_total
            ? `${match.evidence_coverage_supported} of ${match.evidence_coverage_total} role requirements have supporting evidence.`
            : 'No role-fit requirements were extracted.'}</small>
        </div>
        <div className={`match-dimension eligibility-${match.eligibility_status}`}>
          <span>Hard eligibility</span>
          <strong>{displayLabel(match.eligibility_status)}</strong>
          <small>Eligibility is separate from fit. Unknown or unmet constraints are warnings, not blockers.</small>
        </div>
      </div>
      <div className="factor-list">
        {match.breakdown.map((factor) => (
          <div className="factor-row" key={factor.name}>
            <span className="factor-name">{displayLabel(factor.name)}</span>
            <span className="factor-track"><span style={{ width: factor.scored && factor.available_points ? `${Math.min(100, factor.points / factor.available_points * 100)}%` : '0%' }} /></span>
            <span className="factor-score">{factor.scored ? `${Math.round(factor.points)} / ${Math.round(factor.available_points)}` : 'Not scored'}</span>
          </div>
        ))}
      </div>
      {match.eligibility_results.length > 0 && (
        <div className="eligibility-results">
          <div className="subsection-title"><h4>Hard eligibility constraints</h4><span>Explicit evidence only</span></div>
          {match.eligibility_results.map((result) => (
            <div className={`eligibility-result eligibility-${result.status}`} key={`eligibility-${result.requirement_index}`}>
              <span className="eligibility-status">{displayLabel(result.status)}</span>
              <div className="result-copy">
                <strong>{result.description}</strong>
                <small>{result.explanation}</small>
                {result.evidence.length > 0 && <small>{result.evidence.map((item) => `${item.path} · ${evidenceSourceLabel(item.source)}: “${item.quote}”`).join(' · ')}</small>}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="requirement-results">
        <div className="subsection-title"><h4>Requirement-by-requirement</h4><span>{match.requirement_results.filter((item) => item.match_strength === 'strong').length} strong · {match.requirement_results.filter((item) => item.match_strength === 'partial').length} partial</span></div>
        {match.requirement_results.map((result, index) => (
          <div className="result-row" key={`result-${index}`}>
            <span className={`result-mark ${result.match_strength}`}>{result.match_strength === 'not_evidenced' ? <X size={13} /> : <Check size={13} />}</span>
            <div className="result-copy">
              <strong>{result.description}</strong>
              <small>{result.explanation}</small>
              {result.supporting_evidence.length > 0 && <small>{result.supporting_evidence.slice(0, 2).map((item) => `${item.path} · ${evidenceSourceLabel(item.source)}: “${item.quote}”`).join(' · ')}</small>}
            </div>
            <div className="result-tags">
              <span className={`classification-pill ${result.classification}`}>{displayLabel(result.classification)}</span>
              <span className={`match-strength-pill ${result.match_strength}`}>{displayLabel(result.match_strength)}</span>
            </div>
          </div>
        ))}
      </div>
      {match.notes.length > 0 && <div className="match-caveat"><CircleHelp size={15} /><span>{match.notes.join(' ')}</span></div>}
      {match.stale && <div className="match-caveat stale-match-warning"><CircleHelp size={15} /><span>This match used an older profile or job version. Recalculate before drafting or tracking this opportunity.</span></div>}
      <div className="match-action">
        <div><Sparkles size={17} /><span><strong>Ready to make it yours?</strong><small>Any fit score can proceed; every draft is checked against your confirmed profile.</small></span></div>
        <button type="button" className="button button-primary" disabled={Boolean(busy) || match.stale || !match.match_id} onClick={onDraft}>
          {busy === 'draft' ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}
          {draftExists ? 'Create a new draft' : 'Draft my CV'}
        </button>
      </div>
    </section>
  )
}

function CvEditor({
  draft,
  edits,
  busy,
  onChange,
  onSave,
  onVerify,
  onApproveClaim,
  onAddApplication,
  onOpenApplications,
}: {
  draft: CvDraft
  edits: CvDocument | null
  busy: string
  onChange: (document: CvDocument) => void
  onSave: (document: CvDocument) => void
  onVerify: () => void
  onApproveClaim: (path: string) => void
  onAddApplication: () => void
  onOpenApplications: () => void
}) {
  const [activeTab, setActiveTab] = useState<'edit' | 'preview'>('edit')
  // Reviews, approvals, and downloads all belong to the saved version, not to unsaved edits.
  const document = edits ?? draft.document
  const hasUnsavedEdits = edits !== null
  const exportReady = !hasUnsavedEdits && draft.claim_reviews.every((review) =>
    review.status === 'supported' ||
    (review.status === 'uncertain' && review.user_approved),
  )
  const hasPendingReviews = draft.claim_reviews.some((review) => review.status === 'pending')
  function updateClaim(key: 'full_name' | 'location' | 'summary' | 'email' | 'phone' | 'linkedin_url' | 'github_url' | 'portfolio_url', value: string) {
    const existing = document[key]
    if (!existing) return
    onChange({ ...document, [key]: { ...existing, text: value } })
  }
  function updateCollection(key: CvCollectionKey, index: number, text: string) {
    const values = [...document[key]]
    values[index] = { ...values[index], text }
    onChange({ ...document, [key]: values })
  }
  function updateExperience(index: number, key: 'title' | 'company', text: string) {
    const experience = [...document.experience]
    experience[index] = { ...experience[index], [key]: { ...experience[index][key], text } }
    onChange({ ...document, experience })
  }
  function setBullets(index: number, bullets: CvClaim[]) {
    const experience = [...document.experience]
    experience[index] = { ...experience[index], bullets }
    onChange({ ...document, experience })
  }
  function updateBullet(index: number, bulletIndex: number, text: string) {
    setBullets(index, document.experience[index].bullets.map((bullet, position) =>
      position === bulletIndex ? { ...bullet, text: text.replace(/\s*\n\s*/g, ' ') } : bullet,
    ))
  }
  function removeBullet(index: number, bulletIndex: number) {
    setBullets(index, document.experience[index].bullets.filter((_, position) => position !== bulletIndex))
  }
  function addBullet(index: number) {
    const experience = document.experience[index]
    setBullets(index, [...experience.bullets, newBullet(experience, draft.document)])
  }
  const preview = activeTab === 'preview'
  return (
    <section className="cv-editor-section">
      <div className="cv-editor-heading"><div><p className="eyebrow">STEP 04 · YOUR DRAFT</p><h3>Make it sound like you</h3><span>Version {draft.version} · Match {draft.match_score}%</span></div><span className="ai-review-tag"><Sparkles size={14} /> AI-assisted · review before use</span></div>
      <div className="editor-toolbar">
        <div className="editor-tabs" role="tablist" aria-label="CV editing view">
          <button type="button" role="tab" aria-selected={!preview} className={!preview ? 'selected' : ''} onClick={() => setActiveTab('edit')}>Edit content</button>
          <button type="button" role="tab" aria-selected={preview} className={preview ? 'selected' : ''} onClick={() => setActiveTab('preview')}>Preview</button>
        </div>
        <span className={`saved-version${hasUnsavedEdits ? ' has-unsaved-edits' : ''}`}>{hasUnsavedEdits ? <><CircleHelp size={14} /> Unsaved edits</> : <><CheckCircle2 size={14} /> Saved versions · {draft.version}</>}</span>
      </div>
      {preview ? (
        <CvPreview document={withoutBlankClaims(document)} />
      ) : (
        <div className="cv-edit-form">
          <div className="cv-edit-row">
            <label className="evidence-field"><span className="field-label">Name</span><input value={document.full_name.text} onChange={(event) => updateClaim('full_name', event.target.value)} /></label>
            <label className="evidence-field"><span className="field-label">Location</span><input value={document.location?.text ?? ''} disabled={!document.location} placeholder={!document.location ? 'No source-backed location' : undefined} onChange={(event) => updateClaim('location', event.target.value)} /></label>
          </div>
          <div className="cv-edit-row">
            <label className="evidence-field"><span className="field-label">Email</span><input value={document.email?.text ?? ''} disabled={!document.email} onChange={(event) => updateClaim('email', event.target.value)} /></label>
            <label className="evidence-field"><span className="field-label">Phone</span><input value={document.phone?.text ?? ''} disabled={!document.phone} onChange={(event) => updateClaim('phone', event.target.value)} /></label>
            <label className="evidence-field"><span className="field-label">LinkedIn URL</span><input value={document.linkedin_url?.text ?? ''} disabled={!document.linkedin_url} onChange={(event) => updateClaim('linkedin_url', event.target.value)} /></label>
            <label className="evidence-field"><span className="field-label">GitHub URL</span><input value={document.github_url?.text ?? ''} disabled={!document.github_url} onChange={(event) => updateClaim('github_url', event.target.value)} /></label>
            <label className="evidence-field"><span className="field-label">Portfolio / website</span><input value={document.portfolio_url?.text ?? ''} disabled={!document.portfolio_url} onChange={(event) => updateClaim('portfolio_url', event.target.value)} /></label>
          </div>
          <label className="evidence-field"><span className="field-label">Professional summary</span><textarea rows={3} value={document.summary?.text ?? ''} disabled={!document.summary} placeholder={!document.summary ? 'No source-backed summary in this draft' : undefined} onChange={(event) => updateClaim('summary', event.target.value)} /></label>
          <div className="subsection-title"><h4>Skills</h4><span>Edit text without adding unsupported claims</span></div>
          <div className="cv-skill-editor">{document.skills.map((skill, index) => <input key={`cv-skill-${index}`} aria-label={`Skill ${index + 1}`} value={skill.text} onChange={(event) => updateCollection('skills', index, event.target.value)} />)}</div>
          <div className="subsection-title"><h4>Experience</h4><span>{document.experience.length} roles</span></div>
          {document.experience.map((experience, index) => (
            <div className="cv-role-edit" key={`cv-role-${index}`}>
              {cvExperienceHasUserConfirmedDetails(experience) && <span className="source-origin-badge">Includes user-confirmed details not in the uploaded CV</span>}
              <div className="cv-edit-row">
                <label className="evidence-field"><span className="field-label">Role title</span><input value={experience.title.text} onChange={(event) => updateExperience(index, 'title', event.target.value)} /></label>
                <label className="evidence-field"><span className="field-label">Company</span><input value={experience.company.text} onChange={(event) => updateExperience(index, 'company', event.target.value)} /></label>
              </div>
              {experience.bullets.map((bullet, bulletIndex) => (
                <div className="cv-bullet-edit" key={`cv-role-${index}-bullet-${bulletIndex}`}>
                  <label className="evidence-field"><span className="field-label">Achievement {bulletIndex + 1}</span><textarea rows={2} maxLength={1000} value={bullet.text} onChange={(event) => updateBullet(index, bulletIndex, event.target.value)} /></label>
                  <button type="button" className="button button-quiet button-small" aria-label={`Remove achievement ${bulletIndex + 1} from ${experience.title.text || `role ${index + 1}`}`} onClick={() => removeBullet(index, bulletIndex)}><X size={13} /></button>
                </div>
              ))}
              {experience.bullets.length < MAX_BULLETS && <button type="button" className="button button-outline button-small cv-add-bullet" onClick={() => addBullet(index)}><Plus size={14} /> Add achievement</button>}
            </div>
          ))}
          {([
            ['Projects', 'Project', 'projects'],
            ['Certifications', 'Certification', 'certifications'],
            ['Awards', 'Award', 'awards'],
            ['Publications', 'Publication', 'publications'],
            ['Education', 'Education entry', 'education'],
            ['Languages', 'Language', 'languages'],
          ] as const).map(([label, itemLabel, key]) => document[key].length > 0 && (
            <div className="cv-document-list" key={`cv-list-${key}`}>
              <div className="subsection-title"><h4>{label}</h4><span>Edit only source-backed entries</span></div>
              {document[key].map((item, index) => (
                <label className="evidence-field" key={`${key}-${index}`}>
                  <span className="field-label">{itemLabel} {index + 1}</span>
                  <textarea rows={2} value={item.text} onChange={(event) => updateCollection(key, index, event.target.value)} />
                </label>
              ))}
            </div>
          ))}
          {draft.claim_violations.length > 0 && <div className="alert alert-error">{draft.claim_violations.map((violation) => violation.message).join(' ')}</div>}
        </div>
      )}
      <section className="claim-review-panel" aria-label="Claim verification">
        <div className="subsection-title">
          <h4>Claim verification</h4>
          <span>{hasUnsavedEdits ? `Results are for saved version ${draft.version} · save to recheck` : exportReady ? 'Ready to export' : 'Review required before export'}</span>
        </div>
        {hasPendingReviews && (
          <button type="button" className="button button-outline" disabled={Boolean(busy) || hasUnsavedEdits} onClick={onVerify}>
            {busy === 'verify-claims' ? <LoaderCircle size={15} className="spin" /> : <RefreshCw size={15} />}
            Verify all claims
          </button>
        )}
        <div className="claim-review-list">
          {draft.claim_reviews.map((review) => (
            <div className={`claim-review-row ${review.status}`} key={review.path}>
              <span className={`claim-review-status ${review.status}`}>{displayLabel(review.status)}</span>
              <div>
                <strong>{review.path}</strong>
                <small>{review.explanation}</small>
                {review.evidence_paths.length > 0 && <small>Evidence: {review.evidence_paths.join(', ')}</small>}
              </div>
              {review.status === 'uncertain' && (
                review.user_approved
                  ? <span className="claim-approved">Approved for export</span>
                  : <button type="button" className="button button-small button-outline" disabled={Boolean(busy) || hasUnsavedEdits} onClick={() => onApproveClaim(review.path)}>Approve uncertainty</button>
              )}
              {['unsupported', 'contradicted'].includes(review.status) && <span className="claim-blocked">Edit and save to recheck</span>}
            </div>
          ))}
        </div>
      </section>
      <div className="cv-editor-footer">
        <span className="form-hint"><FileCheck2 size={14} /> {hasUnsavedEdits ? 'Save your edits before downloading, approving, or tracking this CV.' : 'Edits are checked against your confirmed profile.'}</span>
        <div className="cv-action-buttons">
          <a className="button button-outline" href={exportReady ? `/cv/drafts/${draft.draft_id}/export.docx` : undefined} aria-disabled={!exportReady} onClick={(event) => { if (!exportReady) event.preventDefault() }}><ArrowDownToLine size={15} /> Word</a>
          <a className="button button-outline" href={exportReady ? `/cv/drafts/${draft.draft_id}/export.pdf` : undefined} aria-disabled={!exportReady} onClick={(event) => { if (!exportReady) event.preventDefault() }}><ArrowDownToLine size={15} /> PDF</a>
          <button type="button" className="button button-primary" disabled={Boolean(busy)} onClick={() => onSave(document)}>{busy === 'save-draft' ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />} Save version</button>
        </div>
      </div>
      <div className="tracker-prompt">
        <div><span className="tracker-icon"><ClipboardCheck size={18} /></span><span><strong>Keep this opportunity moving.</strong><small>Save this role to your application tracker with the draft attached.</small></span></div>
        <button type="button" className="button button-small button-outline" disabled={Boolean(busy) || hasUnsavedEdits} onClick={onAddApplication}>{busy === 'application' ? <LoaderCircle size={14} className="spin" /> : <Plus size={14} />} Track application</button>
      </div>
      <div className="draft-tail-link"><button type="button" className="text-button" onClick={onOpenApplications}>View your application tracker <ArrowRight size={14} /></button></div>
    </section>
  )
}

function CvPreview({ document }: { document: CvDocument }) {
  const contactDetails = [
    document.email?.text,
    document.phone?.text,
    document.linkedin_url?.text,
    document.github_url?.text,
    document.portfolio_url?.text,
  ].filter((value): value is string => Boolean(value))
  return (
    <article className="cv-paper-preview">
      <header>
        <h2>{document.full_name.text}</h2>
        {document.location && <span>{document.location.text}</span>}
        {contactDetails.length > 0 && <div className="cv-contact-line">{contactDetails.join(' · ')}</div>}
      </header>
      {document.summary && <section><h3>Profile</h3><p>{document.summary.text}</p></section>}
      {document.skills.length > 0 && <section><h3>Core skills</h3><p>{document.skills.map((skill) => skill.text).join(' · ')}</p></section>}
      {document.experience.map((experience, index) => (
        <section key={`preview-role-${index}`}>
          <h3>{experience.title.text} <span>·</span> {experience.company.text}</h3>
          {cvExperienceHasUserConfirmedDetails(experience) && <span className="source-origin-badge">Includes user-confirmed details not in the uploaded CV</span>}
          <ul>{experience.bullets.map((bullet, bulletIndex) => <li key={`preview-bullet-${bulletIndex}`}>{bullet.text}</li>)}</ul>
        </section>
      ))}
      {document.projects.length > 0 && <section><h3>Projects</h3><ul>{document.projects.map((item, index) => <li key={`project-${index}`}>{item.text}</li>)}</ul></section>}
      {document.certifications.length > 0 && <section><h3>Certifications</h3><ul>{document.certifications.map((item, index) => <li key={`certification-${index}`}>{item.text}</li>)}</ul></section>}
      {document.awards.length > 0 && <section><h3>Awards</h3><ul>{document.awards.map((item, index) => <li key={`award-${index}`}>{item.text}</li>)}</ul></section>}
      {document.publications.length > 0 && <section><h3>Publications</h3><ul>{document.publications.map((item, index) => <li key={`publication-${index}`}>{item.text}</li>)}</ul></section>}
      {document.education.length > 0 && <section><h3>Education</h3><ul>{document.education.map((item, index) => <li key={`edu-${index}`}>{item.text}</li>)}</ul></section>}
      {document.languages.length > 0 && <section><h3>Languages</h3><p>{document.languages.map((item) => item.text).join(' · ')}</p></section>}
    </article>
  )
}

function BatchProgress({ batch, compact = false }: { batch: Batch; compact?: boolean }) {
  const finished = batch.completed_items + batch.failed_items
  const percentage = batch.total_items ? finished / batch.total_items * 100 : 0
  return (
    <div className={`batch-progress${compact ? ' compact-batch' : ''}`}>
      <div className="batch-progress-top"><span><span className={`batch-state-dot ${batch.status}`} />{displayLabel(batch.status)}</span><strong>{finished}/{batch.total_items}</strong></div>
      <div className="batch-track"><span style={{ width: `${percentage}%` }} /></div>
      {!compact && <div className="batch-items">{batch.items.map((item) => (
        <div className="batch-item-row" key={item.item_id}>
          <span>{item.status === 'completed' ? <CheckCircle2 size={14} /> : item.status === 'failed' ? <X size={14} /> : <LoaderCircle size={14} className={item.status === 'running' ? 'spin' : ''} />}</span>
          <span>Job {item.position + 1}</span>
          <strong className={`batch-item-status ${item.status}`}>{displayLabel(item.status)}</strong>
          {item.error && <small>{item.error}</small>}
        </div>
      ))}</div>}
    </div>
  )
}

function ApplicationsPage({
  applications,
  savedJobs,
  onChangeStatus,
  onRefresh,
  onOpenDraft,
  busy,
}: {
  applications: Application[]
  savedJobs: SavedJob[]
  onChangeStatus: (id: string, status: ApplicationStatus) => void
  onRefresh: () => void
  onOpenDraft: (application: Application) => void
  busy: string
}) {
  return (
    <section className="panel applications-panel">
      <div className="section-title-row">
        <div className="section-icon lavender-icon"><ClipboardCheck size={19} /></div>
        <div><p className="eyebrow">YOUR OPPORTUNITIES</p><h2>Applications, in one place</h2><p className="section-description">Track where things stand and keep your next step visible.</p></div>
        <button type="button" className="button button-quiet refresh-button" disabled={Boolean(busy)} onClick={onRefresh}><RefreshCw size={15} className={busy === 'refresh-applications' ? 'spin' : ''} /> Refresh</button>
      </div>
      {applications.length === 0 ? (
        <div className="application-empty"><span className="empty-illustration"><ClipboardCheck size={25} /></span><h3>Your tracker is ready when you are.</h3><p>After reviewing a match or tailoring a CV, add the role here to follow its progress.</p></div>
      ) : (
        <div className="application-list">
          {applications.map((application) => {
            const saved = savedJobs.find((entry) => entry.id === application.job_id)
            return (
              <article className="application-card" key={application.application_id}>
                <span className="application-mark"><BriefcaseBusiness size={18} /></span>
                <div className="application-info"><h3>{saved?.title ?? 'Tracked role'}</h3><span>{saved?.company ?? 'Company details saved with role'}</span><small>Match {application.match_score}% · Added {new Date(application.created_at).toLocaleDateString()}</small></div>
                <div className="application-status-control"><label htmlFor={`application-${application.application_id}`}>Status</label><div className="select-wrap"><select id={`application-${application.application_id}`} value={application.status} disabled={busy === `status-${application.application_id}`} onChange={(event) => onChangeStatus(application.application_id, event.target.value as ApplicationStatus)}>{APPLICATION_STATUSES.map((status) => <option key={status} value={status}>{displayLabel(status)}</option>)}</select><ChevronDown size={14} /></div></div>
                <div className="application-history">{application.status_history.slice(-3).map((entry, index) => <span key={`${entry.status}-${index}`}><i />{displayLabel(entry.status)}</span>)}</div>
                {application.cv_draft_id && <button type="button" className="application-cv-link" disabled={busy === `open-draft-${application.application_id}`} onClick={() => onOpenDraft(application)}><FileText size={14} /> CV v{application.cv_version ?? 1}</button>}
              </article>
            )
          })}
        </div>
      )}
    </section>
  )
}

function StatusPill({ value }: { value: string }) {
  const normalized = value.toLowerCase().replaceAll(' ', '-')
  return <span className={`status-pill status-${normalized}`}><span />{displayLabel(normalized)}</span>
}

export default App
