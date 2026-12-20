export type EvidenceSource = 'cv' | 'user_confirmed'

export interface EvidenceQuote {
  quote: string
  page: number | null
  source: EvidenceSource
}

export interface EvidenceText {
  value: string
  evidence: EvidenceQuote
}

export interface Role {
  source: EvidenceSource
  title: EvidenceText
  company: EvidenceText
  start_date: EvidenceText | null
  end_date: EvidenceText | null
  bullets: EvidenceText[]
}

export interface Profile {
  full_name: EvidenceText | null
  location: EvidenceText | null
  email: EvidenceText | null
  phone: EvidenceText | null
  linkedin_url: EvidenceText | null
  github_url: EvidenceText | null
  portfolio_url: EvidenceText | null
  roles: Role[]
  skills: EvidenceText[]
  education: EvidenceText[]
  languages: EvidenceText[]
  projects: EvidenceText[]
  certifications: EvidenceText[]
  awards: EvidenceText[]
  publications: EvidenceText[]
}

export interface ProfileHistory {
  profile_id: string
  current_version: number
  versions: Array<{
    profile_id: string
    version: number
    confirmed: boolean
    created_at: string
    profile: Profile
  }>
}

export interface JobEvidenceText {
  value: string
  evidence: { quote: string }
}

export interface JobRequirement {
  description: JobEvidenceText
  classification: 'must' | 'nice' | 'unspecified'
  requirement_type: 'role_fit' | 'eligibility'
}

export interface Job {
  title: JobEvidenceText | null
  company: JobEvidenceText | null
  location: JobEvidenceText | null
  seniority: JobEvidenceText | null
  requirements: JobRequirement[]
}

export interface JobHistory {
  job_id: string
  current_version: number
  versions: Array<{
    job_id: string
    version: number
    confirmed: boolean
    created_at: string
    job: Job
  }>
}

export interface MatchResult {
  match_id: string | null
  created_at: string | null
  stale: boolean
  prompt_version: string | null
  model: string | null
  scoring_version: string | null
  profile_id: string
  profile_version: number
  job_id: string
  job_version: number
  score: number
  label: 'strong_fit' | 'tailor' | 'weak_fit' | 'skip' | 'unscored'
  score_cap_applied: boolean
  role_fit_scored: boolean
  evidence_coverage: number | null
  evidence_coverage_supported: number
  evidence_coverage_total: number
  eligibility_status: 'eligible' | 'not_eligible' | 'unknown' | 'not_required'
  eligibility_results: Array<{
    requirement_index: number
    description: string
    status: 'met' | 'not_met' | 'unknown'
    explanation: string
    evidence: ProfileEvidence[]
  }>
  breakdown: Array<{
    name: string
    points: number
    available_points: number
    scored: boolean
    explanation: string
  }>
  requirement_results: Array<{
    description: string
    classification: 'must' | 'nice' | 'unspecified'
    requirement_type: 'role_fit' | 'eligibility'
    matched: boolean
    match_strength: 'strong' | 'partial' | 'not_evidenced'
    explanation: string
    supporting_evidence: ProfileEvidence[]
  }>
  matched_evidence: ProfileEvidence[]
  gaps: string[]
  notes: string[]
}

export interface ProfileEvidence {
  path: string
  value: string
  quote: string
  page: number | null
  source: EvidenceSource
}

export interface CvClaim {
  text: string
  source_paths: string[]
  source_origin: EvidenceSource | 'mixed'
}

export interface CvExperience {
  title: CvClaim
  company: CvClaim
  start_date: CvClaim | null
  end_date: CvClaim | null
  bullets: CvClaim[]
}

export interface CvDocument {
  full_name: CvClaim
  location: CvClaim | null
  summary: CvClaim | null
  email: CvClaim | null
  phone: CvClaim | null
  linkedin_url: CvClaim | null
  github_url: CvClaim | null
  portfolio_url: CvClaim | null
  skills: CvClaim[]
  experience: CvExperience[]
  education: CvClaim[]
  languages: CvClaim[]
  projects: CvClaim[]
  certifications: CvClaim[]
  awards: CvClaim[]
  publications: CvClaim[]
}

export type ClaimVerificationStatus =
  | 'pending'
  | 'supported'
  | 'uncertain'
  | 'unsupported'
  | 'contradicted'

export interface ClaimReview {
  path: string
  status: ClaimVerificationStatus
  explanation: string
  evidence_paths: string[]
  user_approved: boolean
}

export interface CvDraft {
  draft_id: string
  version: number
  profile_id: string
  profile_version: number
  job_id: string
  job_version: number
  match_id: string | null
  match_score: number
  match_label: string
  created_at: string
  document: CvDocument
  claim_reviews: ClaimReview[]
  claim_violations: Array<{ path: string; message: string }>
  diff: string
}

export type ApplicationStatus =
  | 'saved'
  | 'skipped'
  | 'tailored'
  | 'applied'
  | 'interview'
  | 'rejected'
  | 'offer'

export interface Application {
  application_id: string
  profile_id: string
  profile_version: number
  job_id: string
  job_version: number
  match_id: string | null
  status: ApplicationStatus
  match_score: number
  match_label: string
  cv_draft_id: string | null
  cv_version: number | null
  note: string | null
  created_at: string
  updated_at: string
  status_history: Array<{ status: ApplicationStatus; changed_at: string }>
}

export interface BatchItem {
  item_id: string
  position: number
  status: 'queued' | 'running' | 'completed' | 'failed'
  attempts: number
  queue_job_id: string | null
  job_id: string | null
  draft_id: string | null
  error: string | null
  created_at: string
  updated_at: string
}

export interface Batch {
  batch_id: string
  operation: 'job_extraction' | 'cv_drafting'
  status: 'queued' | 'running' | 'completed' | 'partial_failure' | 'failed'
  total_items: number
  queued_items: number
  running_items: number
  completed_items: number
  failed_items: number
  created_at: string
  updated_at: string
  items: BatchItem[]
}
