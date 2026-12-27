import type { Metadata } from "next";
import Link from "next/link";

import { AppShell } from "@/components/app-shell";
import { AutoRefresh } from "@/components/auto-refresh";
import { CollectionPicker } from "@/components/collection-picker";
import { isImporting } from "@/components/import-status";
import { LoadError } from "@/components/load-error";
import { pageQuery, Pagination, readPage } from "@/components/pagination";
import { SaveButton } from "@/components/save-button";
import { VideoCard, VideoGrid } from "@/components/video-card";
import type { Collection, LibraryChannel, VideoPage } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Latest" };

export default function LatestPage({ searchParams }: PageProps<"/latest">) {
  return (
    <AppShell current="Latest">
      <Latest searchParams={searchParams} />
    </AppShell>
  );
}

async function Latest({
  searchParams,
}: Pick<PageProps<"/latest">, "searchParams">) {
  const page = readPage((await searchParams).page);
  const [collectionsResult, channelsResult, videosResult] = await Promise.all([
    load<Collection[]>("/collections"),
    load<LibraryChannel[]>("/library/channels"),
    load<VideoPage>(`/library/channels/videos?${pageQuery(page)}`),
  ]);
  if ("error" in collectionsResult) {
    return <LoadError message={collectionsResult.error.message} />;
  }
  if ("error" in channelsResult) {
    return <LoadError message={channelsResult.error.message} />;
  }
  if ("error" in videosResult) {
    return <LoadError message={videosResult.error.message} />;
  }
  const channels = channelsResult.data;
  const collections = collectionsResult.data;
  const { total, items } = videosResult.data;
  const importing = channels.some(isImporting);

  return (
    <>
      {importing && <AutoRefresh />}
      <h1 className="mt-4 text-2xl font-semibold tracking-tight">
        Latest from your channels
      </h1>
      <p className="mt-1 text-muted">
        {channels.length === 0 ? (
          <>
            No channels yet.{" "}
            <Link href="/channels" className="text-ink underline">
              Add some
            </Link>{" "}
            to see their newest videos here.
          </>
        ) : (
          <>
            {plural(total, "video")} from {plural(channels.length, "channel")}
            {importing && ". Checking for new videos…"}
          </>
        )}
      </p>
      <VideoGrid>
        {items.map((video) => (
          <VideoCard key={video.id} video={video}>
            <SaveButton video={video} />
            <CollectionPicker video={video} collections={collections} />
          </VideoCard>
        ))}
      </VideoGrid>
      <Pagination path="/latest" page={page} total={total} />
    </>
  );
}
