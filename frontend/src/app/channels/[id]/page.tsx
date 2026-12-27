import type { Metadata } from "next";
import Link from "next/link";

import { AppShell } from "@/components/app-shell";
import { AutoRefresh } from "@/components/auto-refresh";
import { CollectionPicker } from "@/components/collection-picker";
import { ImportStatus, isImporting } from "@/components/import-status";
import { LoadError } from "@/components/load-error";
import { pageQuery, Pagination, readPage } from "@/components/pagination";
import { SaveButton } from "@/components/save-button";
import { VideoCard, VideoGrid } from "@/components/video-card";
import type { Collection, LibraryChannel, VideoPage } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Channel" };

export default function ChannelPage(props: PageProps<"/channels/[id]">) {
  return (
    <AppShell current="Channels">
      <Channel {...props} />
    </AppShell>
  );
}

async function Channel({
  params,
  searchParams,
}: PageProps<"/channels/[id]">) {
  const id = Number((await params).id);
  if (!Number.isInteger(id) || id < 1 || id > 2_147_483_647) {
    return <LoadError message="That channel is not in your library." />;
  }

  const page = readPage((await searchParams).page);
  const path = `/library/channels/${id}`;
  const [collectionsResult, channelResult, videosResult] = await Promise.all([
    load<Collection[]>("/collections"),
    load<LibraryChannel>(path),
    load<VideoPage>(`${path}/videos?${pageQuery(page)}`),
  ]);
  if ("error" in collectionsResult) {
    return <LoadError message={collectionsResult.error.message} />;
  }
  if ("error" in channelResult) {
    return <LoadError message={channelResult.error.message} />;
  }
  if ("error" in videosResult) {
    return <LoadError message={videosResult.error.message} />;
  }
  const channel = channelResult.data;
  const collections = collectionsResult.data;
  const { total, items } = videosResult.data;

  return (
    <>
      {isImporting(channel) && <AutoRefresh />}
      <Link href="/channels" className="text-sm text-muted hover:underline">
        All channels
      </Link>
      <h1 className="mt-3 text-2xl font-semibold tracking-tight">
        {channel.title}
      </h1>
      <p className="mt-1 text-muted">
        {plural(total, "video")} · <ImportStatus channel={channel} />
      </p>
      <VideoGrid>
        {items.map((video) => (
          <VideoCard key={video.id} video={video}>
            <SaveButton video={video} />
            <CollectionPicker video={video} collections={collections} />
          </VideoCard>
        ))}
      </VideoGrid>
      <Pagination path={`/channels/${id}`} page={page} total={total} />
    </>
  );
}
