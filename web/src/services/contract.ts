// Request bodies and response mapping for the API (api/schemas). No imports, so
// the Python test suite can run this file with Node against the real schemas.

export type Severity = 'clear' | 'caution' | 'conflict';

export interface SearchResult {
  patent_number: string;
  title: string;
  abstract: string;
  inventors: string[];
  filing_date: string;
  assignee?: string;
  relevance_score?: number;
  overlap_features?: string[];
  severity?: Severity;
}

export interface ApiSearchResult {
  patent_id: string;
  title: string;
  abstract?: string | null;
  patent_date?: string | null;
  inventors?: Array<{ first: string; last: string }>;
  assignees?: Array<{ organization?: string | null }>;
  relevance_score?: number | null;
}

export function searchRequest(description: string) {
  return { query: description };
}

export function toSearchResult(r: ApiSearchResult): SearchResult {
  return {
    patent_number: r.patent_id,
    title: r.title,
    abstract: r.abstract ?? '',
    inventors: (r.inventors ?? []).map((i) => `${i.first} ${i.last}`),
    filing_date: r.patent_date ?? '',
    assignee: r.assignees?.[0]?.organization ?? undefined,
    relevance_score: r.relevance_score ?? undefined,
  };
}

export function analyzeRequest(projectId: string, description: string, results: SearchResult[]) {
  return {
    project_id: projectId,
    invention_description: description,
    // The API takes at most 50 references.
    references: results.slice(0, 50).map((r) => ({
      patent_id: r.patent_number,
      title: r.title,
      abstract: r.abstract || null,
    })),
    checks: ['prior_art', 'novelty', 'obviousness', 'eligibility', 'claims', 'specification'],
  };
}

export interface AnalyzeResponse {
  summary: string;
  checks_skipped: Record<string, string>;
  results: Array<{
    module: string;
    status: Severity;
    findings: Array<{ description: string; severity: 'low' | 'medium' | 'high' }>;
  }>;
}

export interface AnalysisView {
  /** 'incomplete' when nothing was found but some checks did not run. */
  overall_severity: Severity | 'incomplete';
  summary: string;
  findings: Array<{ aspect: string; severity: Severity; detail: string }>;
}

export function toAnalysis(response: AnalyzeResponse): AnalysisView {
  const statuses = response.results.map((r) => r.status);
  let overall: AnalysisView['overall_severity'] = 'clear';
  if (statuses.includes('conflict')) overall = 'conflict';
  else if (statuses.includes('caution')) overall = 'caution';
  else if (statuses.length === 0 || Object.keys(response.checks_skipped).length > 0) {
    overall = 'incomplete';
  }
  const bySeverity = { low: 'clear', medium: 'caution', high: 'conflict' } as const;
  return {
    overall_severity: overall,
    summary: response.summary,
    findings: response.results.flatMap((r) =>
      r.findings.map((f) => ({
        aspect: r.module,
        severity: bySeverity[f.severity],
        detail: f.description,
      })),
    ),
  };
}

export function draftRequest(projectId: string, description: string, filingFormat: string) {
  return { project_id: projectId, invention_description: description, filing_format: filingFormat };
}

export function pipelineRequest(projectId: string, description: string, filingFormat: string) {
  return draftRequest(projectId, description, filingFormat);
}

export interface ApiApplication {
  title: string;
  abstract?: string | null;
  specification: { summary: string; detailed_description: string };
  claims: unknown[];
}

export interface DraftView {
  title: string;
  abstract: string;
  specification_preview: string;
  claims_count: number;
}

export function toDraft(application: ApiApplication): DraftView {
  return {
    title: application.title,
    abstract: application.abstract ?? '',
    specification_preview:
      application.specification.detailed_description || application.specification.summary,
    claims_count: application.claims.length,
  };
}
