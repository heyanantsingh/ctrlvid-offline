import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";

import { addChannels, removeChannel } from "@/app/actions";
import { AddLinksForm } from "@/components/add-links-form";
import { AppShell } from "@/components/app-shell";
import { AutoRefresh } from "@/components/auto-refresh";
import { ImportStatus, isImporting } from "@/components/import-status";
import { KeyNeeded } from "@/components/key-needed";
import { LoadError } from "@/components/load-error";
import { RemoveButton } from "@/components/remove-button";
import { SyncButton } from "@/components/sync-button";
import type { LibraryChannel } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Channels" };

export default function ChannelsPage() {
  return (
    <AppShell current="Channels">
      <Channels />
    </AppShell>
  );
}

async function Channels() {
  const result = await load<LibraryChannel[]>("/library/channels");
  if ("error" in result) return <LoadError message={result.error.message} />;
  const channels = result.data;

  return (
    <>
      {channels.some(isImporting) && <AutoRefresh />}
      <KeyNeeded />
      <AddLinksForm
        label="Add channels"
        placeholder="Paste channel links or @handles, one or many"
        action={addChannels}
      />
      <h1 className="mt-10 text-2xl font-semibold tracking-tight">
        Your channels
      </h1>
      <p className="mt-1 text-muted">
        {channels.length === 0
          ? "No channels yet. Paste one above to import its latest videos."
          : plural(channels.length, "channel")}
        {channels.some((channel) => channel.next_sync_at) &&
          ". New videos are added automatically while CtrlVid is running."}
      </p>
      <ul className="mt-6 divide-y divide-line border-y border-line empty:hidden">
        {channels.map((channel) => (
          <ChannelRow key={channel.id} channel={channel} />
        ))}
      </ul>
    </>
  );
}

function ChannelRow({ channel }: { channel: LibraryChannel }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 py-4">
      <Link
        href={`/channels/${channel.id}`}
        className="group flex min-w-0 flex-1 basis-72 items-center gap-4 rounded-md"
      >
        <span className="relative size-12 shrink-0 overflow-hidden rounded-full bg-panel">
          {channel.thumbnail_url && (
            <Image
              unoptimized
              // Google refuses these pictures when told which site asked.
              referrerPolicy="no-referrer"
              // Google resizes to the number after "=s".
              src={channel.thumbnail_url.replace(/=s\d+/, "=s96")}
              alt=""
              fill
              sizes="48px"
              className="object-cover"
            />
          )}
        </span>
        <span className="min-w-0">
          <span className="block truncate font-medium group-hover:underline">
            {channel.title}
          </span>
          <span className="block text-sm text-muted">
            {plural(channel.video_count, "video")} ·{" "}
            <ImportStatus channel={channel} />
          </span>
        </span>
      </Link>
      <div className="flex flex-wrap items-center gap-1">
        {!isImporting(channel) &&
          channel.latest_import?.status !== "paused" && (
            <SyncButton id={channel.id} title={channel.title} />
          )}
        <RemoveButton
          title={channel.title}
          action={removeChannel.bind(null, channel.id)}
        />
      </div>
    </li>
  );
}
