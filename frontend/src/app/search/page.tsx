import type { Metadata } from "next";

import { AppShell } from "@/components/app-shell";
import { CollectionPicker } from "@/components/collection-picker";
import { LoadError } from "@/components/load-error";
import { PAGE_SIZE, Pagination, readPage } from "@/components/pagination";
import { SaveButton } from "@/components/save-button";
import {
  type Search,
  SearchForm,
  scopes,
  sorts,
} from "@/components/search-form";
import { VideoCard, VideoGrid } from "@/components/video-card";
import type { Collection, LibraryChannel, SearchPage } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Search" };

type Params = Awaited<PageProps<"/search">["searchParams"]>;

export default function SearchRoute(props: PageProps<"/search">) {
  return (
    <AppShell current="Search">
      <SearchView {...props} />
    </AppShell>
  );
}

const list = (value: string | string[] | undefined) =>
  value === undefined ? [] : [value].flat();

function readSearch(params: Params): Search {
  const pick = <T extends string>(
    options: readonly { value: T }[],
    value: string | string[] | undefined,
  ) => options.find((option) => option.value === value)?.value;

  return {
    q: (list(params.q)[0] ?? "").trim().slice(0, 200),
    scope: pick(scopes, params.scope) ?? "all",
    sort: pick(sorts, params.sort) ?? "relevance",
    channels: list(params.channel)
      .map(Number)
      .filter((id) => Number.isInteger(id) && id > 0 && id < 2 ** 31)
      .slice(0, 500),
    collection: /^[1-9]\d{0,8}$/.exec(list(params.collection)[0] ?? "")?.[0] ?? "",
  };
}

async function SearchView({ searchParams }: PageProps<"/search">) {
  const params = await searchParams;
  const search = readSearch(params);
  const page = readPage(params.page);

  const request = new URLSearchParams({
    q: search.q,
    scope: search.scope,
    sort: search.sort,
    limit: String(PAGE_SIZE),
    offset: String((page - 1) * PAGE_SIZE),
  });
  search.channels.forEach((id) => request.append("channel_id", String(id)));
  if (search.collection) request.set("collection_id", search.collection);

  const [collections, channels, results] = await Promise.all([
    load<Collection[]>("/collections"),
    load<LibraryChannel[]>("/library/channels"),
    search.q ? load<SearchPage>(`/search?${request}`) : null,
  ]);
  if ("error" in collections) {
    return <LoadError message={collections.error.message} />;
  }
  if ("error" in channels) {
    return <LoadError message={channels.error.message} />;
  }

  return (
    <>
      <SearchForm
        // A fresh form per search, so Back shows the right choices.
        key={JSON.stringify(search)}
        search={search}
        channels={channels.data}
        collections={collections.data}
      />
      {results &&
        ("error" in results ? (
          <LoadError message={results.error.message} />
        ) : (
          <Results
            search={search}
            page={page}
            results={results.data}
            collections={collections.data}
          />
        ))}
    </>
  );
}

function Results({
  search,
  page,
  results,
  collections,
}: {
  search: Search;
  page: number;
  results: SearchPage;
  collections: Collection[];
}) {
  const { total, corrected, terms, items, related } = results;
  const query = new URLSearchParams({
    q: search.q,
    scope: search.scope,
    sort: search.sort,
  });
  search.channels.forEach((id) => query.append("channel", String(id)));
  if (search.collection) query.set("collection", search.collection);
  const where = collections.find(({ id }) => String(id) === search.collection);

  return (
    <>
      <h1 className="mt-10 text-2xl font-semibold tracking-tight break-words">
        {total === 0
          ? `No ${related.length > 0 ? "exact matches for" : "videos match"} “${search.q}”`
          : `${plural(total, "video")} for “${corrected ?? search.q}”`}
        {where && ` in ${where.name}`}
      </h1>
      {total === 0 && (
        <p className="mt-1 text-muted">
          {related.length > 0
            ? "No title, description, channel name or transcript has all of those words. Try fewer or different ones"
            : "Every word has to appear in the title, description, channel name or transcript. Try fewer or different words"}
          {(search.scope !== "all" ||
            search.channels.length > 0 ||
            search.collection) &&
            ", or search everything"}
          .
        </p>
      )}
      {corrected && (
        <p className="mt-1 text-muted">
          Nothing matched “{search.q}”, so the spelling was corrected.
        </p>
      )}
      {items.length > 0 && (
        <VideoGrid>
          {items.map((video) => (
            <VideoCard
              key={video.id}
              video={video}
              terms={terms}
              // The title speaks for itself when that's where the match is.
              snippet={
                video.matched_in.includes("title") ? null : video.snippet
              }
              spoken={video.spoken}
            >
              <SaveButton video={video} />
              <CollectionPicker video={video} collections={collections} />
            </VideoCard>
          ))}
        </VideoGrid>
      )}
      <Pagination path="/search" query={query} page={page} total={total} />
      {related.length > 0 && (
        <section className="mt-12 border-t border-line pt-8">
          <h2 className="text-xl font-semibold tracking-tight">
            Similar in meaning
          </h2>
          <p className="mt-1 text-muted">
            The closest videos, and moments in your transcripts, whichever
            words or language they use.
          </p>
          <VideoGrid>
            {related.map((video) => (
              <VideoCard key={video.id} video={video} spoken={video.spoken}>
                <SaveButton video={video} />
                <CollectionPicker video={video} collections={collections} />
              </VideoCard>
            ))}
          </VideoGrid>
        </section>
      )}
    </>
  );
}
