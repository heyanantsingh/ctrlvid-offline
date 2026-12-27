import Link from "next/link";

import {
  getAllTranscripts,
  getTranscript,
  stopAllTranscripts,
  stopTranscript,
} from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import { AutoRefresh } from "@/components/auto-refresh";
import type { CatalogVideo, TranscriptOverview } from "@/lib/api";
import { formatTime, plural } from "@/lib/format";

export const isTranscribing = ({ transcript_job: job }: CatalogVideo) =>
  job?.state === "waiting" || job?.state === "working";

/** How far a video's transcript is, if it's waiting for one. */
export function TranscriptStatus({ video }: { video: CatalogVideo }) {
  const job = video.transcript_job;
  if (!job) return null;

  if (job.state === "failed") {
    return (
      <span className="text-danger">
        {video.has_transcript ? "No new transcript." : "No transcript."}{" "}
        {job.problem}
      </span>
    );
  }

  const total = Math.ceil((video.duration_seconds ?? 0) / 60);
  const done = Math.floor(job.done_seconds / 60);
  const progress = done > 0 && ` ${done} of ${total} minutes done.`;

  if (job.state === "paused") {
    return (
      <span className="text-accent">
        Transcript on hold. {job.problem}
        {progress}
        {job.resume_at && ` Continues ${formatTime(job.resume_at)}.`}
      </span>
    );
  }
  return (
    <span>
      {job.state === "working"
        ? "Getting the transcript."
        : "Waiting for a transcript."}
      {progress}
    </span>
  );
}

/** Starts, shows and stops getting one video's transcript. */
export function TranscriptControls({ video }: { video: CatalogVideo }) {
  const job = video.transcript_job;

  if (!job || job.state === "failed") {
    return (
      <div>
        {job && (
          <p className="mb-2 text-sm">
            <TranscriptStatus video={video} />
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <ActionButton look="main" action={getTranscript.bind(null, video.id)}>
            {job
              ? "Try again"
              : video.has_transcript
                ? "Get a new transcript"
                : "Get transcript"}
          </ActionButton>
          {job && (
            <ActionButton action={stopTranscript.bind(null, video.id)}>
              Dismiss
            </ActionButton>
          )}
        </div>
        <p className="mt-2 max-w-3xl text-sm text-muted">
          Google&rsquo;s AI listens to the video and writes down what&rsquo;s
          said, usually within a few minutes. Only the video&rsquo;s link is
          sent.
          {video.has_transcript && " It replaces this one once it's ready."}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {isTranscribing(video) && <AutoRefresh />}
      <p role="status">
        <TranscriptStatus video={video} />
      </p>
      {job.state === "paused" && (
        <ActionButton action={getTranscript.bind(null, video.id)}>
          Try now
        </ActionButton>
      )}
      <ActionButton action={stopTranscript.bind(null, video.id)}>
        Stop
      </ActionButton>
    </div>
  );
}

/** Gets transcripts for the whole library. */
export function LibraryTranscripts({
  overview: { ready, missing, waiting, resume_at, problem },
}: {
  overview: TranscriptOverview;
}) {
  if (missing + waiting === 0) return null;
  if (!ready) {
    return (
      <p className="mt-4 rounded-lg bg-panel px-4 py-3 text-sm">
        With a free Gemini key, CtrlVid can write down what’s said in your
        videos, so you can search and ask about it.{" "}
        <Link href="/settings" className="underline">
          Add a key
        </Link>
      </p>
    );
  }

  return (
    <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-panel px-4 py-3 text-sm">
      {waiting > 0 && !resume_at && <AutoRefresh />}
      <p role="status">
        {waiting === 0
          ? `${plural(missing, "video")} without a transcript. With one, you can search and ask about what's said.`
          : resume_at
            ? `${plural(waiting, "transcript")} on hold. ${problem ?? ""} Continues ${formatTime(resume_at)}.`
            : `Getting transcripts, shortest videos first. ${waiting.toLocaleString("en")} to go.`}
      </p>
      {missing > 0 && (
        <ActionButton look="outlined" action={getAllTranscripts}>
          {waiting === 0
            ? "Get all transcripts"
            : `Get ${missing.toLocaleString("en")} more`}
        </ActionButton>
      )}
      {resume_at && missing === 0 && (
        <ActionButton action={getAllTranscripts}>Try now</ActionButton>
      )}
      {waiting > 0 && (
        <ActionButton action={stopAllTranscripts}>Stop</ActionButton>
      )}
    </div>
  );
}
