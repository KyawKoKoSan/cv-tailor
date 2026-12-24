import type { CvClaim, CvDocument, CvExperience } from './types'

const MAX_SOURCE_PATHS = 8

function isFilled(claim: CvClaim | null): claim is CvClaim {
  return Boolean(claim?.text.trim())
}

function optional(claim: CvClaim | null): CvClaim | null {
  return isFilled(claim) ? claim : null
}

/** Drop fields the user emptied. The API rejects blank claims. */
export function withoutBlankClaims(document: CvDocument): CvDocument {
  return {
    ...document,
    location: optional(document.location),
    summary: optional(document.summary),
    email: optional(document.email),
    phone: optional(document.phone),
    linkedin_url: optional(document.linkedin_url),
    github_url: optional(document.github_url),
    portfolio_url: optional(document.portfolio_url),
    skills: document.skills.filter(isFilled),
    education: document.education.filter(isFilled),
    languages: document.languages.filter(isFilled),
    projects: document.projects.filter(isFilled),
    certifications: document.certifications.filter(isFilled),
    awards: document.awards.filter(isFilled),
    publications: document.publications.filter(isFilled),
    experience: document.experience.map((experience) => ({
      ...experience,
      bullets: experience.bullets.filter(isFilled),
    })),
  }
}

/** Return a message when a field that every CV needs has been left empty. */
export function requiredFieldError(document: CvDocument): string | null {
  if (!isFilled(document.full_name)) return 'Enter a name before saving this CV.'
  const incomplete = document.experience.findIndex(
    (experience) => !isFilled(experience.title) || !isFilled(experience.company),
  )
  return incomplete === -1
    ? null
    : `Enter a role title and company for experience ${incomplete + 1} before saving.`
}

/**
 * Start an empty bullet that cites the role's own evidence, so the server can check it.
 * Evidence comes from the saved draft too, so a removed bullet can still be rewritten.
 */
export function newBullet(experience: CvExperience, saved: CvDocument): CvClaim {
  const rolePrefix = experience.title.source_paths[0]?.match(/^roles\[\d+\]\./)?.[0]
  const savedBullets = saved.experience.flatMap((entry) => entry.bullets)
  const paths = [
    ...experience.bullets.flatMap((bullet) => bullet.source_paths),
    ...savedBullets.flatMap((bullet) => bullet.source_paths)
      .filter((path) => rolePrefix && path.startsWith(rolePrefix)),
    ...experience.title.source_paths,
    ...experience.company.source_paths,
  ]
  return {
    text: '',
    source_paths: [...new Set(paths)].slice(0, MAX_SOURCE_PATHS),
    source_origin: 'cv',
  }
}
