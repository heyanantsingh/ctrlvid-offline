import type { Metadata } from "next";
import Link from "next/link";

import { AppShell } from "@/components/app-shell";
import { AskBox } from "@/components/ask-box";
import { LoadError } from "@/components/load-error";
import type { AskStatus, Collection } from "@/lib/api";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Ask" };

export default function AskPage() {
  return (
    <AppShell current="Ask">
      <Ask />
    </AppShell>
  );
}

async function Ask() {
  const [status, collections] = await Promise.all([
    load<AskStatus>("/ask"),
    load<Collection[]>("/collections"),
  ]);
  if ("error" in status) return <LoadError message={status.error.message} />;
  if ("error" in collections) {
    return <LoadError message={collections.error.message} />;
  }
  const { ready, services, reads_all, has_transcripts } = status.data;

  if (!ready) return <SetUp />;

  return (
    <>
      <AskBox
        hasTranscripts={has_transcripts}
        collections={collections.data}
      />
      <p className="mt-10 max-w-3xl border-t border-line pt-4 text-sm text-muted">
        {reads_all
          ? `Your questions, and the transcripts or descriptions needed to answer them, are sent to ${services[0]}${services.length > 1 ? `, or parts of them to ${services[1]} if that has no room` : ""}.`
          : `Your questions, and the parts of your videos’ text that match them, are sent to ${services[0]}${services.length > 1 ? `, or to ${services[1]} when that has reached its limit or isn’t responding` : ""}.`}
        {services[0] === "Groq" &&
          " With a Gemini key, whole transcripts are read instead."}
      </p>
    </>
  );
}

function SetUp() {
  return (
    <div className="max-w-2xl">
      <h1 className="text-2xl font-semibold tracking-tight">
        Ask questions about your videos
      </h1>
      <p className="mt-2 text-muted">
        Get a short answer, with links to the moments it comes from. An online
        AI service writes it, so this needs a free Gemini key first. Searching
        doesn’t.
      </p>
      <Link
        href="/settings"
        className="mt-6 inline-block rounded-md bg-accent px-4 py-2 font-medium text-on-accent"
      >
        Add a key
      </Link>
      <p className="mt-6 text-sm text-muted">
        Your questions, and the transcripts or descriptions needed to answer
        them, will be sent to that service.
      </p>
    </div>
  );
}
