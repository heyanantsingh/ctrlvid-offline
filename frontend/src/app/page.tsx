import { addVideos, removeVideo } from "@/app/actions";
import { AddLinksForm } from "@/components/add-links-form";
import { AppShell } from "@/components/app-shell";
import { CollectionPicker } from "@/components/collection-picker";
import { KeyNeeded } from "@/components/key-needed";
import { LoadError } from "@/components/load-error";
import { pageQuery, Pagination, readPage } from "@/components/pagination";
import { RemoveButton } from "@/components/remove-button";
import { LibraryTranscripts } from "@/components/transcript-status";
import { VideoCard, VideoGrid } from "@/components/video-card";
import type { Collection, TranscriptOverview, VideoPage } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export default function VideosPage({ searchParams }: PageProps<"/">) {
  return (
    <AppShell current="Videos">
      <Videos searchParams={searchParams} />
    </AppShell>
  );
}

async function Videos({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const page = readPage((await searchParams).page);
  const [collectionsResult, videosResult, transcriptsResult] = await Promise.all([
    load<Collection[]>("/collections"),
    load<VideoPage>(`/library/videos?${pageQuery(page)}`),
    load<TranscriptOverview>("/library/transcripts"),
  ]);
  if ("error" in collectionsResult) {
    return <LoadError message={collectionsResult.error.message} />;
  }
  if ("error" in videosResult) {
    return <LoadError message={videosResult.error.message} />;
  }
  const collections = collectionsResult.data;
  const { total, items } = videosResult.data;

  return (
    <>
      <KeyNeeded />
      <AddLinksForm
        label="Add videos"
        placeholder="Paste YouTube video links, one or many"
        action={addVideos}
      />
      <h1 className="mt-10 text-2xl font-semibold tracking-tight">
        Your videos
      </h1>
      <p className="mt-1 text-muted">
        {total === 0
          ? "Nothing saved yet. Paste a YouTube link above to add your first video."
          : `${plural(total, "video")}, newest additions first`}
      </p>
      {"data" in transcriptsResult && (
        <LibraryTranscripts overview={transcriptsResult.data} />
      )}
      <VideoGrid>
        {items.map((video) => (
          <VideoCard key={video.id} video={video}>
            <CollectionPicker video={video} collections={collections} />
            <RemoveButton
              title={video.title}
              note={
                video.collection_ids.length > 0
                  ? "This also takes it out of your collections."
                  : undefined
              }
              action={removeVideo.bind(null, video.id)}
            />
          </VideoCard>
        ))}
      </VideoGrid>
      <Pagination path="/" page={page} total={total} />
    </>
  );
}
