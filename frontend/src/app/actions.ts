"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import {
  type AddVideosResult,
  type Answer,
  type ApiKeyName,
  type AskSource,
  api,
  ApiError,
  type ChannelSearch,
  type Collection,
  endSession,
  type Exchange,
  type HindiLetters,
  startSession,
} from "@/lib/api";
import { plural } from "@/lib/format";

const MAX_VIDEO_LINKS = 500;
// Going through hours of transcripts takes time, and may need another try.
const ASK_TIMEOUT = 280_000;

export type LoginState = { error?: string; email?: string };

export async function login(
  _previous: LoginState,
  form: FormData,
): Promise<LoginState> {
  const email = String(form.get("email") ?? "");

  try {
    const { access_token } = await api<{ access_token: string }>(
      "/auth/login",
      {
        method: "POST",
        body: new URLSearchParams({
          username: email,
          password: String(form.get("password") ?? ""),
        }),
      },
    );
    await startSession(access_token);
  } catch (error) {
    if (error instanceof ApiError) return { error: error.message, email };
    throw error;
  }

  redirect("/");
}

/** Create the first account of a new CtrlVid, and log in. */
export async function createAccount(
  _previous: LoginState,
  form: FormData,
): Promise<LoginState> {
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");

  if (!/^[^\s@]+@[^\s@]+$/.test(email)) {
    return { error: "That doesn't look like an email address.", email };
  }
  if (password.length < 8) {
    return { error: "Use at least 8 characters for the password.", email };
  }
  if (password !== form.get("repeated")) {
    return { error: "The passwords aren't the same.", email };
  }
  if (form.get("agreed") !== "yes") {
    return { error: "Agree to the privacy page and terms first.", email };
  }

  try {
    const { access_token } = await api<{ access_token: string }>(
      "/setup/account",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      },
    );
    await startSession(access_token);
  } catch (error) {
    if (error instanceof ApiError) return { error: error.message, email };
    throw error;
  }

  redirect("/settings");
}

export async function logout() {
  try {
    await api("/auth/logout", { method: "POST" });
  } catch (error) {
    // An expired token or stopped server shouldn't trap anyone here.
    if (!(error instanceof ApiError)) throw error;
  }
  await endSession();
  redirect("/login");
}

/** Delete the account and its library, and log out. */
export async function deleteAccount(): Promise<ActionResult> {
  try {
    await api("/auth/me", { method: "DELETE" });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status !== 401) return { error: error.message };
  }
  await endSession();
  // Goes on to the first page if this was the only account.
  redirect("/login");
}

export type AddState = {
  message?: string;
  problems?: string[];
  failed?: boolean;
  /** Put back in the box so nothing has to be pasted again. */
  links?: string;
};

/** Post the pasted links, or return the message to show instead. */
async function postLinks<T>(
  path: string,
  form: FormData,
  limit: number,
): Promise<{ result: T } | { problem: AddState }> {
  const links = String(form.get("links") ?? "");
  const urls = links.split(/[\s,]+/).filter(Boolean);

  if (urls.length === 0) {
    return {
      problem: { failed: true, message: "Paste at least one YouTube link." },
    };
  }
  if (urls.length > limit) {
    return {
      problem: {
        failed: true,
        message: `That's ${urls.length} links. Add up to ${limit} at a time.`,
        links,
      },
    };
  }

  try {
    const result = await api<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ urls }),
    });
    refresh();
    return { result };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { problem: { failed: true, message: error.message, links } };
  }
}

function summarize(
  noun: string,
  added: number,
  saved: number,
  problems: string[],
): AddState {
  const message = [
    added > 0 && `Added ${plural(added, noun)}.`,
    saved > 0 && `${plural(saved, noun)} already in your library.`,
  ]
    .filter(Boolean)
    .join(" ");

  return {
    message: message || "Nothing was added.",
    failed: added + saved === 0,
    problems,
  };
}

export async function addVideos(
  _previous: AddState,
  form: FormData,
): Promise<AddState> {
  const posted = await postLinks<AddVideosResult>(
    "/library/videos",
    form,
    MAX_VIDEO_LINKS,
  );
  if ("problem" in posted) return posted.problem;

  const { result } = posted;
  return summarize(
    "video",
    result.added_ids.length,
    result.already_saved_ids.length,
    [
      ...result.invalid.map((link) => `${link}: not a YouTube video link`),
      ...result.unavailable_ids.map(
        (id) =>
          `${id}: private or deleted, or not shown without a YouTube key`,
      ),
      ...result.channel_unresolved_ids.map((id) => `${id}: channel not found`),
    ],
  );
}

/** Find channels on YouTube by name, link or @name. */
export async function findChannels(
  wanted: string,
): Promise<{ found: ChannelSearch } | { error: string }> {
  const q = String(wanted).trim();
  if (!q) return { error: "Type a channel's name, or paste its link." };
  if (q.length > 10_000) {
    return { error: "That's too much at once. Paste fewer links." };
  }

  try {
    const query = new URLSearchParams({ q });
    return {
      found: await api<ChannelSearch>(`/library/channels/search?${query}`),
    };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error: error.message };
  }
}

type ActionResult = { error?: string };

async function change(path: string, method: string): Promise<ActionResult> {
  try {
    await api(path, { method });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    // 404 means it's already gone, so just show the current list.
    if (error.status !== 404) return { error: error.message };
  }
  refresh();
  return {};
}

/** Send something, or return the message to show if that fails. */
async function send(
  path: string,
  method: string,
  body: object,
): Promise<ActionResult> {
  try {
    await api(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error: error.message };
  }
  refresh();
  return {};
}

export async function saveVideo(id: number) {
  return change(`/library/videos/${Number(id)}`, "PUT");
}

export async function removeVideo(id: number) {
  return change(`/library/videos/${Number(id)}`, "DELETE");
}

/** Follow channels, given their YouTube IDs. */
export async function followChannels(youtubeIds: string[]) {
  return send("/library/channels", "POST", { urls: youtubeIds });
}

export async function removeChannel(id: number) {
  return change(`/library/channels/${Number(id)}`, "DELETE");
}

export async function syncChannel(id: number) {
  return change(`/library/channels/${Number(id)}/sync`, "POST");
}

const collectionPath = (id: number) => `/collections/${Number(id)}`;

/** Send a collection's name, or return the message to show instead. */
async function sendName(
  path: string,
  method: string,
  name: string,
): Promise<{ collection: Collection } | { error: string }> {
  const trimmed = String(name).trim();
  if (!trimmed) return { error: "Give the collection a name." };

  try {
    const collection = await api<Collection>(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: trimmed }),
    });
    return { collection };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error: error.message };
  }
}

/** Create a collection, and put a video in it if one is given. */
export async function createCollection(
  name: string,
  videoId?: number,
): Promise<ActionResult> {
  const sent = await sendName("/collections", "POST", name);
  if ("error" in sent) return sent;
  if (videoId !== undefined) {
    return addToCollection(sent.collection.id, videoId);
  }
  refresh();
  return {};
}

export async function renameCollection(
  id: number,
  name: string,
): Promise<ActionResult> {
  const sent = await sendName(collectionPath(id), "PATCH", name);
  if ("error" in sent) return sent;
  refresh();
  return {};
}

export async function deleteCollection(id: number): Promise<ActionResult> {
  const result = await change(collectionPath(id), "DELETE");
  if (result.error) return result;
  redirect("/collections");
}

export async function addToCollection(id: number, videoId: number) {
  return change(`${collectionPath(id)}/videos/${Number(videoId)}`, "PUT");
}

export async function removeFromCollection(id: number, videoId: number) {
  return change(`${collectionPath(id)}/videos/${Number(videoId)}`, "DELETE");
}

const transcriptPath = (videoId: number) =>
  `/videos/${Number(videoId)}/transcript`;

/** Add or replace a video's transcript. */
export async function saveTranscript(
  videoId: number,
  text: string,
): Promise<ActionResult> {
  try {
    await api(transcriptPath(videoId), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: String(text) }),
    });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error: error.message };
  }
  refresh();
  return {};
}

export async function removeTranscript(videoId: number) {
  return change(transcriptPath(videoId), "DELETE");
}

/** Have AI write a video's transcript, in the background. */
export async function getTranscript(videoId: number) {
  return change(`${transcriptPath(videoId)}/job`, "POST");
}

export async function stopTranscript(videoId: number) {
  return change(`${transcriptPath(videoId)}/job`, "DELETE");
}

export async function getAllTranscripts() {
  return change("/library/transcripts", "POST");
}

export async function stopAllTranscripts() {
  return change("/library/transcripts", "DELETE");
}

/** Answer a question from the user's own videos. */
export async function ask(
  question: string,
  source: AskSource,
  collection: number | null,
  /** The conversation so far, oldest first. */
  earlier: Exchange[],
): Promise<{ answer: Answer } | { error: string }> {
  try {
    const answer = await api<Answer>(
      "/ask",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question,
          source,
          collection_id: collection,
          earlier,
        }),
      },
      ASK_TIMEOUT,
    );
    return { answer };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error: error.message };
  }
}

const keyPath = (name: ApiKeyName) =>
  `/setup/keys/${encodeURIComponent(String(name))}`;

/** Have the server try a key out, and use it if it works. */
export async function saveKey(
  name: ApiKeyName,
  key: string,
): Promise<ActionResult> {
  const trimmed = String(key).trim();
  if (!/^[!-~]{8,500}$/.test(trimmed)) {
    return { error: "That doesn't look like a key. Copy it again." };
  }

  try {
    await api(keyPath(name), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: trimmed }),
    });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error: error.message };
  }
  refresh();
  return {};
}

/** Whether new videos get a transcript without asking for it. */
export async function setAutomatic(on: boolean) {
  return send("/setup/preferences", "PATCH", {
    automatic_transcripts: on === true,
  });
}

/** The letters Hindi is written in, in transcripts from now on. */
export async function setHindiLetters(letters: HindiLetters) {
  return send("/setup/preferences", "PATCH", { hindi_letters: letters });
}

export async function removeKey(name: ApiKeyName) {
  return change(keyPath(name), "DELETE");
}
