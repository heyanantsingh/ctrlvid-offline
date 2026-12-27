import type { Metadata } from "next";
import Link from "next/link";

import { removeFromCollection } from "@/app/actions";
import { AppShell } from "@/components/app-shell";
import { CollectionPicker } from "@/components/collection-picker";
import { CollectionTitle } from "@/components/collection-title";
import { LoadError } from "@/components/load-error";
import { pageQuery, Pagination, readPage } from "@/components/pagination";
import { RemoveButton } from "@/components/remove-button";
import { VideoCard, VideoGrid } from "@/components/video-card";
import type { Collection, VideoPage } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Collection" };

export default function CollectionPage(props: PageProps<"/collections/[id]">) {
  return (
    <AppShell current="Collections">
      <CollectionView {...props} />
    </AppShell>
  );
}

async function CollectionView({
  params,
  searchParams,
}: PageProps<"/collections/[id]">) {
  const id = Number((await params).id);
  if (!Number.isInteger(id) || id < 1 || id > 2_147_483_647) {
    return <LoadError message="You don't have that collection." />;
  }

  const page = readPage((await searchParams).page);
  const [collectionsResult, videosResult] = await Promise.all([
    load<Collection[]>("/collections"),
    load<VideoPage>(`/collections/${id}/videos?${pageQuery(page)}`),
  ]);
  if ("error" in collectionsResult) {
    return <LoadError message={collectionsResult.error.message} />;
  }
  if ("error" in videosResult) {
    return <LoadError message={videosResult.error.message} />;
  }
  const collections = collectionsResult.data;
  const { total, items } = videosResult.data;
  const collection = collections.find((one) => one.id === id);
  if (!collection) {
    return <LoadError message="You don't have that collection." />;
  }

  return (
    <>
      <Link
        href="/collections"
        className="text-sm text-muted hover:underline"
      >
        All collections
      </Link>
      <CollectionTitle key={id} id={id} name={collection.name} />
      <p className="mt-1 text-muted">
        {total === 0
          ? "No videos yet. Use “Add to collection” under any video to put it here."
          : `${plural(total, "video")}, newest additions first`}
      </p>
      <VideoGrid>
        {items.map((video) => (
          <VideoCard key={video.id} video={video}>
            <CollectionPicker video={video} collections={collections} />
            <RemoveButton
              title={`${video.title} from ${collection.name}`}
              note="It stays in Videos."
              action={removeFromCollection.bind(null, id, video.id)}
            />
          </VideoCard>
        ))}
      </VideoGrid>
      <Pagination path={`/collections/${id}`} page={page} total={total} />
    </>
  );
}
