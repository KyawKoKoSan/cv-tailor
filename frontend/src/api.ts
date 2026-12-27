import type {
  Application,
  ApplicationStatus,
  Batch,
  CvDocument,
  CvDraft,
  Job,
  JobHistory,
  MatchResult,
  Profile,
  ProfileHistory,
} from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = await response.json() as { detail?: unknown }
      if (typeof body.detail === 'string') message = body.detail
      else if (body.detail) message = readableDetail(body.detail)
    } catch {
      // Keep the HTTP status when the server does not return JSON.
    }
    throw new ApiError(message, response.status)
  }
  return response.json() as Promise<T>
}

function readableDetail(detail: unknown): string {
  if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') {
    const violations = 'claim_violations' in detail && Array.isArray(detail.claim_violations)
      ? detail.claim_violations.flatMap((item) =>
          item && typeof item === 'object' && 'message' in item && typeof item.message === 'string'
            ? [item.message]
            : [],
        )
      : []
    return violations.length ? `${detail.message} ${violations.join(' ')}` : detail.message
  }
  return JSON.stringify(detail)
}

function jsonBody(value: unknown): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(value),
  }
}

export const api = {
  uploadProfile(file: File): Promise<{ profile_id: string; pages: number | null; text: string }> {
    const form = new FormData()
    form.append('file', file)
    return request('/profile/upload', { method: 'POST', body: form })
  },

  extractProfile(profileId: string): Promise<{ profile: Profile }> {
    return request(`/profile/${profileId}/extract`, { method: 'POST' })
  },

  getProfile(profileId: string): Promise<ProfileHistory> {
    return request(`/profile/${profileId}`)
  },

  confirmProfile(profileId: string, profile: Profile): Promise<ProfileHistory['versions'][number]> {
    return request(`/profile/${profileId}/confirm`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(profile),
    })
  },

  extractJob(description: string): Promise<{ job_id: string; job: Job }> {
    return request('/jobs/extract', jsonBody({ description }))
  },

  getJob(jobId: string): Promise<JobHistory> {
    return request(`/jobs/${jobId}`)
  },

  confirmJob(jobId: string, job: Job): Promise<JobHistory['versions'][number]> {
    return request(`/jobs/${jobId}/confirm`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(job),
    })
  },

  match(profileId: string, jobId: string): Promise<MatchResult> {
    return request('/matches', jsonBody({ profile_id: profileId, job_id: jobId }))
  },

  getMatchHistory(profileId: string, jobId: string): Promise<{ matches: MatchResult[] }> {
    const query = new URLSearchParams({ profile_id: profileId, job_id: jobId })
    return request(`/matches?${query}`)
  },

  getMatch(matchId: string): Promise<MatchResult> {
    return request(`/matches/${matchId}`)
  },

  createDraft(profileId: string, jobId: string, matchId: string): Promise<CvDraft> {
    return request('/cv/drafts', jsonBody({
      profile_id: profileId,
      job_id: jobId,
      match_id: matchId,
    }))
  },

  getDraft(draftId: string): Promise<CvDraft> {
    return request(`/cv/drafts/${draftId}`)
  },

  verifyDraft(draftId: string): Promise<CvDraft> {
    return request(`/cv/drafts/${draftId}/verify`, { method: 'POST' })
  },

  approveUncertainClaim(draftId: string, claimPath: string): Promise<CvDraft> {
    return request(
      `/cv/drafts/${draftId}/approve-uncertain`,
      jsonBody({ claim_paths: [claimPath] }),
    )
  },

  saveDraft(draftId: string, document: CvDocument): Promise<CvDraft> {
    return request(`/cv/drafts/${draftId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(document),
    })
  },

  getApplications(): Promise<{ applications: Application[] }> {
    return request('/applications')
  },

  createApplication(input: {
    profile_id: string
    job_id: string
    match_id?: string
    status: ApplicationStatus
    cv_draft_id?: string
    cv_version?: number
  }): Promise<Application> {
    return request('/applications', jsonBody(input))
  },

  updateApplication(id: string, status: ApplicationStatus): Promise<Application> {
    return request(`/applications/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    })
  },

  submitJobBatch(descriptions: string[]): Promise<Batch> {
    return request('/batches/job-extractions', jsonBody({ descriptions }))
  },

  getBatch(batchId: string): Promise<Batch> {
    return request(`/batches/${batchId}`)
  },
}
