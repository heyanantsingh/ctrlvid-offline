import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";

import { createCollection } from "@/app/actions";
import { AppShell } from "@/components/app-shell";
import { LoadError } from "@/components/load-error";
import { NameForm } from "@/components/name-form";
import { fastThumbnail, VideoGrid } from "@/components/video-card";
import type { Collection } from "@/lib/api";
import { plural } from "@/lib/format";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Collections" };

export default function CollectionsPage() {
  return (
    <AppShell current="Collections">
      <Collections />
    </AppShell>
  );
}

async function create(name: string) {
  "use server";
  return createCollection(name);
}

async function Collections() {
  const result = await load<Collection[]>("/collections");
  if ("error" in result) return <LoadError message={result.error.message} />;
  const collections = result.data;

  return (
    <>
      <div className="max-w-lg">
        <NameForm label="New collection" submitLabel="Create" action={create} />
      </div>
      <h1 className="mt-10 text-2xl font-semibold tracking-tight">
        Your collections
      </h1>
      <p className="mt-1 text-muted">
        {collections.length === 0
          ? "No collections yet. Create one above, then use “Add to collection” under any video."
          : plural(collections.length, "collection")}
      </p>
      <VideoGrid>
        {collections.map(({ id, name, video_count, thumbnail_url }) => (
          <li key={id}>
            <Link
              href={`/collections/${id}`}
              className="group block rounded-lg"
            >
              <span className="relative block aspect-video overflow-hidden rounded-lg bg-panel">
                {thumbnail_url && (
                  <Image
                    unoptimized
                    referrerPolicy="no-referrer"
                    src={fastThumbnail(thumbnail_url)}
                    alt=""
                    fill
                    className="object-cover"
                  />
                )}
              </span>
              <span className="mt-2.5 line-clamp-2 leading-snug font-medium break-words group-hover:underline">
                {name}
              </span>
              <span className="mt-1 block text-sm text-muted">
                {plural(video_count, "video")}
              </span>
            </Link>
          </li>
        ))}
      </VideoGrid>
    </>
  );
}
