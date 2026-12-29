// Written by web/api_types.py. Don't edit.

export interface CheckIn {
  revision_id: string;
}

export interface CheckOut {
  id: string;
  project_id: string;
  revision_id: string;
  state: CheckState;
  problem: string | null;
  done: number;
  total: number;
  reused: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  ahead: number;
  counts: Record<Status, number>;
}

export type CheckState = "waiting" | "running" | "done" | "failed";

export interface Citation {
  text: string;
  context: string;
  names: string[];
  year: string | null;
  numbers: number[];
  reference_ids: string[];
}

export interface CitationProblem {
  kind: "not_listed" | "never_cited" | "duplicate";
  text: string;
  context: string;
  reference_ids: string[];
}

export interface Credentials {
  email: string;
  password: string;
}

export interface Difference {
  field: "title" | "authors" | "year" | "doi" | "arxiv";
  printed: string;
  found: string;
  belongs_to: WorkRecord | null;
}

export interface ReadDocument {
  kind: "docx" | "bib" | "ris";
  references: Reference[];
  citations: Citation[];
  citation_problems: CitationProblem[];
  notes: string[];
}

export interface ExtractedOut {
  revision: RevisionOut;
  document: ReadDocument;
}

export interface MeOut {
  email: string;
  csrf_token: string;
  largest_upload: number;
}

export interface NewPassword {
  current: string;
  new: string;
}

export interface NoteIn {
  note: string;
}

export interface NoteOut {
  note: string;
  at: string;
}

export interface OutboundOut {
  at: string;
  service: string;
  purpose: string;
  content: string;
}

export interface OutboundPage {
  total: number;
  entries: OutboundOut[];
}

export interface Person {
  family: string;
  given: string;
}

export interface ProjectIn {
  title: string;
}

export interface ProjectOut {
  id: string;
  title: string;
  created_at: string;
  revisions: RevisionOut[];
}

export interface ProjectSummary {
  id: string;
  title: string;
  created_at: string;
  latest: RevisionOut | null;
}

export interface WorkRecord {
  service: string;
  title: string;
  other_titles: string[];
  authors: Person[];
  years: number[];
  venue: string | null;
  other_venues: string[];
  volume: string | null;
  first_page: string | null;
  last_page: string | null;
  type: RefType;
  doi: string | null;
  other_dois: string[];
  url: string | null;
  retracted: boolean;
}

export type RefType = "article" | "book" | "chapter" | "conference" | "thesis" | "report" | "preprint" | "dataset" | "software" | "web" | "other";

export interface Reference {
  id: string;
  raw: string;
  label: string;
  type: RefType;
  title: string | null;
  authors: Person[];
  more_authors: boolean;
  year: number | null;
  venue: string | null;
  doi: string | null;
  arxiv: string | null;
}

export interface ReportOut {
  check: CheckOut;
  revision: RevisionOut;
  results: ResultOut[];
  citation_problems: CitationProblem[];
  notes: string[];
}

export interface ResultOut {
  reference: Reference;
  status: Status;
  match: WorkRecord | null;
  closest: WorkRecord | null;
  differences: Difference[];
  notes: string[];
  searched: string[];
  key: string;
  looked_up_at: string;
  checked_by_hand: NoteOut | null;
  cited_in: string[];
  title: string;
}

export interface RevisionOut {
  id: string;
  number: number;
  file_name: string;
  size: number;
  uploaded_at: string;
  state: RevisionState;
  problem: string | null;
  references: number;
  citations: number;
  check: CheckOut | null;
}

export type RevisionState = "reading" | "ready" | "unreadable";

export type Status = "verified" | "differs" | "unverified" | "retracted" | "not_checked";
