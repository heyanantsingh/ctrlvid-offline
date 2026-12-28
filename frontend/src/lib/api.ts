import "server-only";

import { cookies, headers } from "next/headers";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";
const SESSION_COOKIE = "ctrlvid_session";
// Matches the backend's default access_token_minutes.
const SESSION_SECONDS = 60 * 60 * 24;

/** How far AI is with writing down what's said in a video. */
export type TranscriptJob = {
  state: "waiting" | "working" | "paused" | "failed";
  done_seconds: number;
  resume_at: string | null;
  /** Why it's paused or failed. */
  problem: string | null;
};

export type CatalogVideo = {
  id: number;
  youtube_video_id: string;
  title: string;
  thumbnail_url: string | null;
  published_at: string | null;
  duration_seconds: number | null;
  view_count: number | null;
  availability_status: string;
  channel_title: string;
  /** Whether you saved this video on its own. */
  saved: boolean;
  /** Your collections it's in. */
  collection_ids: number[];
  /** Whether you've added what is said in it. */
  has_transcript: boolean;
  /** Set while waiting for one written by AI, or if that failed. */
  transcript_job: TranscriptJob | null;
};

export type VideoTranscript = {
  video: CatalogVideo;
  /** Empty without a transcript. Times are missing if it came without. */
  passages: { start_seconds: number | null; text: string }[];
  by_ai: boolean;
  /** Whether AI could write one. */
  can_transcribe: boolean;
};

export type TranscriptOverview = {
  /** False until the server has a key for Gemini. */
  ready: boolean;
  /** Your saved videos that could get a transcript. */
  missing: number;
  /** Videos waiting for one now. */
  waiting: number;
  /** Set if all of those are held up, for example by a daily limit. */
  resume_at: string | null;
  problem: string | null;
};

export type Collection = {
  id: number;
  name: string;
  video_count: number;
  thumbnail_url: string | null;
};

export type VideoPage = { total: number; items: CatalogVideo[] };

export type SpokenMatch = {
  start_seconds: number | null;
  snippet: string;
  /** In a search, all moments with as many of the words as this one. */
  times?: number[];
};

export type SearchHit = CatalogVideo & {
  matched_in: ("title" | "channel" | "description" | "transcript")[];
  snippet: string | null;
  /** The best moment in your transcript. */
  spoken: SpokenMatch | null;
};

export type SearchPage = {
  total: number;
  /** What was searched for instead, if the query looked misspelled. */
  corrected: string | null;
  terms: string[];
  items: SearchHit[];
  /**
   * Similar in meaning, without containing every word. `spoken` is the
   * closest moment in your transcript, if there's a close one.
   */
  related: (CatalogVideo & { spoken: SpokenMatch | null })[];
};

export type AskStatus = {
  /** False until the server has a key for an AI service. */
  ready: boolean;
  /** Where questions are sent: the first, or if that's full, the next. */
  services: string[];
  /** Whether the first gets whole transcripts, not just what matches. */
  reads_all: boolean;
  has_transcripts: boolean;
};

/** What's said in videos, or their titles and descriptions. */
export type AskSource = "transcripts" | "descriptions";

export type AnswerSource = {
  video_id: number;
  youtube_video_id: string;
  video_title: string;
  channel_title: string;
  /** False if the text is the video's description. */
  spoken: boolean;
  start_seconds: number | null;
  text: string;
};

/** Both are empty if nothing in your library answers the question. */
export type Answer = {
  /** Each part's `sources` count from 1. */
  parts: { text: string; sources: number[] }[];
  sources: AnswerSource[];
};

/** A question asked before, which the next one may build on. */
export type Exchange = {
  question: string;
  /** Empty if nothing was found. */
  answer: string;
  video_titles: string[];
};

export type LibraryChannel = {
  id: number;
  youtube_channel_id: string;
  title: string;
  custom_url: string | null;
  thumbnail_url: string | null;
  video_count: number;
  last_synced_at: string | null;
  /** When it's next checked automatically, unless importing or turned off. */
  next_sync_at: string | null;
  latest_import: {
    status:
      | "queued"
      | "running"
      | "paused"
      | "completed"
      | "failed"
      | "cancelled";
    processed: number;
    next_resume_at: string | null;
    last_error: string | null;
  } | null;
};

/** A channel on YouTube that you could follow. */
export type FoundChannel = {
  youtube_channel_id: string;
  title: string;
  handle: string | null;
  description: string;
  thumbnail_url: string | null;
  /** Missing if the channel hides it. */
  subscribers: number | null;
};

export type ChannelSearch = {
  channels: FoundChannel[];
  /** Links that lead nowhere. */
  not_found: string[];
  /** False if these are the channels of links or @names. */
  by_name: boolean;
};

export type AddVideosResult = {
  added_ids: string[];
  already_saved_ids: string[];
  unavailable_ids: string[];
  channel_unresolved_ids: string[];
  invalid: string[];
};

export type SetupStatus = {
  /** False until the first account is created. */
  has_account: boolean;
};

export type HindiLetters = "english" | "hindi";

export type Preferences = {
  /** Whether new videos get a transcript without asking for it. */
  automatic_transcripts: boolean;
  /** The letters Hindi is written in, in transcripts. */
  hindi_letters: HindiLetters;
};

export type ApiKeyName = "youtube" | "gemini" | "ai";

export type ApiKeys = {
  keys: {
    name: ApiKeyName;
    is_set: boolean;
    /** False if it comes from .env, so it can't be removed in the app. */
    is_saved: boolean;
  }[];
  /** The service the "ai" key is for. */
  ai_service: string;
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Call the backend as the logged-in user. Throws ApiError on any failure. */
export async function api<T>(
  path: string,
  init: RequestInit = {},
  timeout = 60_000,
): Promise<T> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  const requestHeaders = new Headers(init.headers);
  if (token) requestHeaders.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/v1${path}`, {
      ...init,
      headers: requestHeaders,
      signal: AbortSignal.timeout(timeout),
    });
  } catch {
    throw new ApiError(0, "CtrlVid's server isn't responding. Is it running?");
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new ApiError(
      response.status,
      typeof detail === "string" ? detail : "Something went wrong.",
    );
  }

  return response.status === 204 ? (undefined as T) : response.json();
}

export async function startSession(token: string) {
  const isHttps = (await headers()).get("x-forwarded-proto") === "https";
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: isHttps,
    maxAge: SESSION_SECONDS,
  });
}

export async function endSession() {
  (await cookies()).delete(SESSION_COOKIE);
}
