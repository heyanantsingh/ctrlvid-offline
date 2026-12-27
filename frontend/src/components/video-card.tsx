import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";

import { Highlight } from "@/components/highlight";
import { MomentLine } from "@/components/moment-line";
import { TranscriptStatus } from "@/components/transcript-status";
import type { CatalogVideo, SpokenMatch } from "@/lib/api";
import {
  formatDate,
  formatDuration,
  formatViews,
  watchUrl,
} from "@/lib/format";

export function VideoGrid({ children }: { children: ReactNode }) {
  return (
    <ul className="mt-6 grid gap-x-5 gap-y-8 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {children}
    </ul>
  );
}

/** The 640px picture is always there when the 1280px one is. */
export const fastThumbnail = (url: string) =>
  url.replace("/maxresdefault.", "/sddefault.");

export function VideoCard({
  video,
  terms = [],
  snippet,
  spoken,
  children,
}: {
  video: CatalogVideo;
  /** Words to highlight. */
  terms?: string[];
  /** Part of the description to show. */
  snippet?: string | null;
  /** A moment in the transcript to point at. */
  spoken?: SpokenMatch | null;
  /** Controls shown under the card. */
  children?: ReactNode;
}) {
  const facts = [
    video.view_count !== null && formatViews(video.view_count),
    video.published_at && formatDate(video.published_at),
  ].filter(Boolean);
  const moment = spoken?.start_seconds ?? null;
  const found = new URLSearchParams();
  if (spoken && terms.length > 0) found.set("find", terms.join(" "));
  if (moment !== null) found.set("at", String(moment));

  return (
    <li className="flex flex-col">
      <a
        href={watchUrl(video.youtube_video_id)}
        target="_blank"
        rel="noreferrer"
        className="group rounded-lg"
      >
        <div className="relative aspect-video overflow-hidden rounded-lg bg-panel">
          {video.thumbnail_url && (
            <Image
              // Straight from YouTube: through our own server, slow images
              // use up the browser's connections and hold up navigation.
              src={fastThumbnail(video.thumbnail_url)}
              unoptimized
              referrerPolicy="no-referrer"
              alt=""
              fill
              className="object-cover"
            />
          )}
          {video.duration_seconds !== null && (
            <span className="absolute right-1.5 bottom-1.5 rounded bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white tabular-nums">
              {formatDuration(video.duration_seconds)}
            </span>
          )}
        </div>
        <h2
          title={video.title}
          className="mt-2.5 line-clamp-2 leading-snug font-medium group-hover:underline"
        >
          <Highlight text={video.title} terms={terms} />
        </h2>
      </a>
      <p className="mt-1 text-sm text-muted">
        <Highlight text={video.channel_title} terms={terms} />
      </p>
      <p className="text-sm text-muted">{facts.join(" · ")}</p>
      {video.availability_status !== "available" && (
        <p className="text-sm text-danger">No longer on YouTube</p>
      )}
      {video.transcript_job && (
        <p className="mt-1 text-sm text-muted">
          <TranscriptStatus video={video} />
        </p>
      )}
      {snippet && (
        <p className="mt-1.5 line-clamp-3 text-sm break-words text-muted">
          In description: <Highlight text={snippet} terms={terms} />
        </p>
      )}
      {spoken?.times && spoken.times.length > 0 && video.duration_seconds && (
        <div className="mt-1.5">
          <MomentLine
            times={spoken.times}
            duration={video.duration_seconds}
            current={moment}
            href={(time) => watchUrl(video.youtube_video_id, time)}
          />
        </div>
      )}
      {spoken && (
        <p className="mt-1.5 line-clamp-5 text-sm break-words text-muted">
          {moment !== null ? (
            <a
              href={watchUrl(video.youtube_video_id, moment)}
              target="_blank"
              rel="noreferrer"
              className="text-accent hover:underline"
            >
              Said at {formatDuration(moment)}
            </a>
          ) : (
            "In transcript"
          )}
          : <Highlight text={spoken.snippet} terms={terms} />
        </p>
      )}
      <div className="mt-1 -ml-1.5 flex flex-wrap items-center">
        {children}
        <Link
          href={`/videos/${video.id}${found.size > 0 ? `?${found}` : ""}`}
          aria-label={`${video.has_transcript ? "Transcript of" : "Add a transcript to"} ${video.title}`}
          className="rounded px-1.5 py-1 text-sm text-muted hover:text-ink hover:underline"
        >
          {video.has_transcript ? "Transcript" : "Add transcript"}
        </Link>
      </div>
    </li>
  );
}
