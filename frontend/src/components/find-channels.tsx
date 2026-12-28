"use client";

import Image from "next/image";
import { useId, useState, useTransition } from "react";

import { findChannels, followChannels } from "@/app/actions";
import { ActionButton } from "@/components/action-button";
import type { ChannelSearch, FoundChannel } from "@/lib/api";
import { formatCount } from "@/lib/format";

/** Finds channels by name or link, to pick the right one and follow it. */
export function FindChannels({
  followed,
}: {
  /** The YouTube IDs of your channels. */
  followed: string[];
}) {
  const id = useId();
  const [wanted, setWanted] = useState("");
  const [error, setError] = useState<string>();
  const [result, setResult] = useState<ChannelSearch>();
  const [pending, startTransition] = useTransition();
  const others =
    result?.channels.filter(
      (channel) => !followed.includes(channel.youtube_channel_id),
    ) ?? [];

  function find() {
    if (pending) return;
    startTransition(async () => {
      const answer = await findChannels(wanted);
      setResult("found" in answer ? answer.found : undefined);
      setError("error" in answer ? answer.error : undefined);
    });
  }

  return (
    <div className="max-w-3xl">
      <form
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          find();
        }}
      >
        <label htmlFor={id} className="text-sm font-medium">
          Find a channel
        </label>
        <div className="mt-1.5 flex flex-wrap gap-2">
          <input
            id={id}
            type="search"
            value={wanted}
            onChange={(event) => setWanted(event.target.value)}
            required
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="A name, like TED. Links and @names work too"
            className="min-w-0 flex-1 basis-60 rounded-md border border-line bg-panel px-3 py-2.5 text-base placeholder:text-muted"
          />
          <button
            aria-disabled={pending}
            className="rounded-md bg-accent px-5 py-2.5 font-medium text-on-accent aria-disabled:opacity-60"
          >
            {pending ? "Searching…" : "Search"}
          </button>
        </div>
      </form>
      <div role="status" className="mt-2 text-sm text-danger empty:hidden">
        {error ||
          result?.not_found.map((link) => (
            <p key={link} className="break-all">
              {link}: no such channel. Try its name.
            </p>
          ))}
      </div>
      {result && (
        <section aria-label="Channels found" className="mt-5">
          <div className="flex items-center justify-between gap-4">
            <h2 className="font-semibold">
              {result.channels.length > 0
                ? "Channels found"
                : "No channels found"}
            </h2>
            <button
              type="button"
              onClick={() => {
                setResult(undefined);
                setWanted("");
              }}
              className="rounded px-1.5 py-1 text-sm text-muted hover:underline"
            >
              Close
            </button>
          </div>
          {result.channels.length === 0 && (
            <p className="mt-1 text-muted">
              Try another spelling, or paste the channel’s link.
            </p>
          )}
          <ul className="mt-2 divide-y divide-line border-y border-line empty:hidden">
            {result.channels.map((channel) => (
              <Found
                key={channel.youtube_channel_id}
                channel={channel}
                isFollowed={!others.includes(channel)}
              />
            ))}
          </ul>
          {result.by_name === false && others.length > 1 && (
            <div className="mt-3">
              <ActionButton
                look="outlined"
                action={() =>
                  followChannels(others.map((one) => one.youtube_channel_id))
                }
              >
                Follow all {others.length}
              </ActionButton>
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function Found({
  channel,
  isFollowed,
}: {
  channel: FoundChannel;
  isFollowed: boolean;
}) {
  const { youtube_channel_id: id, title, handle, description } = channel;
  const facts = [
    handle,
    channel.subscribers !== null &&
      `${formatCount(channel.subscribers)} subscribers`,
  ].filter(Boolean);

  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
      <a
        href={`https://www.youtube.com/channel/${id}`}
        target="_blank"
        rel="noreferrer"
        className="group flex min-w-0 flex-1 basis-60 items-center gap-4 rounded-md"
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
            {title}
          </span>
          <span className="block truncate text-sm text-muted">
            {facts.join(" · ")}
          </span>
          {description && (
            <span className="line-clamp-1 text-sm text-muted">
              {description}
            </span>
          )}
        </span>
      </a>
      {isFollowed ? (
        <span role="status" className="px-4 py-2 text-sm text-accent">
          Following
        </span>
      ) : (
        <ActionButton
          look="outlined"
          action={() => followChannels([id])}
          label={`Follow ${title}`}
        >
          Follow
        </ActionButton>
      )}
    </li>
  );
}
