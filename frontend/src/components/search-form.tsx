import Form from "next/form";

import { CollectionSelect } from "@/components/collection-select";
import type { Collection, LibraryChannel } from "@/lib/api";

export const scopes = [
  { value: "all", label: "Everything" },
  { value: "channels", label: "Channels" },
  { value: "videos", label: "Saved videos" },
] as const;

export const sorts = [
  { value: "relevance", label: "Best match" },
  { value: "newest", label: "Newest" },
  { value: "views", label: "Most viewed" },
] as const;

export type Search = {
  q: string;
  scope: (typeof scopes)[number]["value"];
  sort: (typeof sorts)[number]["value"];
  channels: number[];
  /** A collection's ID, or empty for all videos. */
  collection: string;
};

export function SearchForm({
  search,
  channels,
  collections,
}: {
  search: Search;
  channels: LibraryChannel[];
  collections: Collection[];
}) {
  return (
    <Form action="/search">
      <label htmlFor="q" className="text-sm font-medium">
        Search your library
      </label>
      <div className="mt-1.5 flex gap-3">
        <input
          id="q"
          name="q"
          type="search"
          defaultValue={search.q}
          maxLength={200}
          autoFocus={!search.q}
          placeholder="Describe a video, or use words from its title"
          className="w-full min-w-0 flex-1 rounded-md border border-line bg-panel px-3 py-2.5 text-base placeholder:text-muted"
        />
        <button className="rounded-md bg-accent px-5 py-2.5 font-medium text-on-accent">
          Search
        </button>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-8 gap-y-3 text-sm">
        <fieldset className="flex flex-wrap gap-x-4 gap-y-2">
          <legend className="sr-only">Where to search</legend>
          {scopes.map(({ value, label }) => (
            <label key={value} className="flex items-center gap-1.5">
              <input
                type="radio"
                name="scope"
                value={value}
                defaultChecked={value === search.scope}
                className="accent-accent"
              />
              {label}
            </label>
          ))}
        </fieldset>
        <CollectionSelect
          name="collection"
          collections={collections}
          defaultValue={search.collection}
        />
        <label className="flex items-center gap-2">
          Sort by
          <select
            name="sort"
            defaultValue={search.sort}
            className="rounded-md border border-line bg-panel px-2 py-1.5"
          >
            {sorts.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {channels.length > 0 && (
        <details open={search.channels.length > 0} className="mt-3 text-sm">
          <summary className="w-fit cursor-pointer rounded text-muted hover:text-ink">
            Only certain channels
            {search.channels.length > 0 &&
              ` (${search.channels.length} selected)`}
          </summary>
          <div className="mt-2 grid max-h-56 gap-x-5 gap-y-2 overflow-y-auto rounded-md border border-line p-3 sm:grid-cols-2 lg:grid-cols-4">
            {channels.map((channel) => (
              <label key={channel.id} className="flex min-w-0 gap-2">
                <input
                  type="checkbox"
                  name="channel"
                  value={channel.id}
                  defaultChecked={search.channels.includes(channel.id)}
                  className="accent-accent"
                />
                <span className="truncate">{channel.title}</span>
              </label>
            ))}
          </div>
        </details>
      )}
    </Form>
  );
}
