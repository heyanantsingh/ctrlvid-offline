import type { Metadata } from "next";

import { AppShell } from "@/components/app-shell";
import { Highlight } from "@/components/highlight";
import { LoadError } from "@/components/load-error";
import { ScrollHere } from "@/components/scroll-here";
import { TranscriptEditor } from "@/components/transcript-editor";
import { TranscriptControls } from "@/components/transcript-status";
import type { VideoTranscript } from "@/lib/api";
import { formatDuration, watchUrl } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Transcript" };

export default function VideoPage(props: PageProps<"/videos/[id]">) {
  return (
    <AppShell>
      <Transcript {...props} />
    </AppShell>
  );
}

async function Transcript({ params, searchParams }: PageProps<"/videos/[id]">) {
  const id = Number((await params).id);
  if (!Number.isInteger(id) || id < 1 || id > 2_147_483_647) {
    return <LoadError message="That video is not in your library." />;
  }

  const result = await load<VideoTranscript>(`/videos/${id}/transcript`);
  if ("error" in result) return <LoadError message={result.error.message} />;
  const { video, passages, by_ai, can_transcribe } = result.data;

  // The words and the moment found, when coming from a search result.
  const query = await searchParams;
  const find = [query.find ?? ""].flat()[0];
  const terms = find.slice(0, 500).split(" ").filter(Boolean);
  const found = passages.findIndex(
    ({ start_seconds }) =>
      start_seconds !== null && String(start_seconds) === query.at,
  );

  return (
    <>
      <h1 className="mt-4 max-w-3xl text-2xl font-semibold tracking-tight break-words">
        {video.title}
      </h1>
      <p className="mt-1 text-muted">
        {video.channel_title} ·{" "}
        <a
          href={watchUrl(video.youtube_video_id)}
          target="_blank"
          rel="noreferrer"
          className="text-ink underline"
        >
          Watch on YouTube
        </a>
      </p>
      <div className="mt-6">
        <TranscriptEditor
          // Starts afresh once AI starts or finishes.
          key={`${id} ${video.transcript_job !== null}`}
          videoId={id}
          title={video.title}
          hasTranscript={passages.length > 0}
          automatic={
            can_transcribe && <TranscriptControls video={video} />
          }
          busy={video.transcript_job !== null}
        />
      </div>
      {by_ai && passages.length > 0 && (
        <p className="mt-2 max-w-3xl text-sm text-muted">
          Written by AI. Names can be misspelled, and times a few seconds off.
        </p>
      )}
      <ol className="mt-4 max-w-3xl space-y-3 empty:hidden">
        {passages.map(({ start_seconds, text }, index) => (
          <li
            key={index}
            aria-current={index === found || undefined}
            className="flex gap-4 rounded-md aria-[current]:bg-panel aria-[current]:ring-8 aria-[current]:ring-panel"
          >
            {index === found && <ScrollHere />}
            {start_seconds !== null && (
              <a
                href={watchUrl(video.youtube_video_id, start_seconds)}
                target="_blank"
                rel="noreferrer"
                aria-label={`Watch from ${formatDuration(start_seconds)}`}
                className="w-14 shrink-0 text-right text-accent tabular-nums hover:underline"
              >
                {formatDuration(start_seconds)}
              </a>
            )}
            <p className="min-w-0 leading-relaxed break-words">
              <Highlight text={text} terms={terms} />
            </p>
          </li>
        ))}
      </ol>
    </>
  );
}
