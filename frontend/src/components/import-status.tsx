import type { LibraryChannel } from "@/lib/api";
import { formatTime, plural } from "@/lib/format";

export function isImporting({ latest_import: job }: LibraryChannel) {
  return job?.status === "queued" || job?.status === "running";
}

export function ImportStatus({ channel }: { channel: LibraryChannel }) {
  const job = channel.latest_import;

  if (job?.status === "running") {
    return <span>Importing, {plural(job.processed, "video")} checked</span>;
  }
  if (job?.status === "queued") {
    return (
      <span>{job.last_error ? "Retrying shortly" : "Waiting to import"}</span>
    );
  }
  if (job?.status === "paused") {
    return (
      <span className="text-accent">
        Daily YouTube quota used up.
        {job.next_resume_at &&
          ` Continues ${formatTime(job.next_resume_at)}`}
      </span>
    );
  }
  if (job?.status === "failed") {
    return (
      <span className="text-danger">
        Import failed. {job.last_error}
        {channel.next_sync_at &&
          ` Tries again ${formatTime(channel.next_sync_at)}.`}
      </span>
    );
  }
  return (
    <span>
      {channel.last_synced_at
        ? `Checked ${formatTime(channel.last_synced_at)}`
        : "Not imported yet"}
    </span>
  );
}
