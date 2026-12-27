"use client";

import Link from "next/link";
import { useActionState, useState } from "react";

import { ask } from "@/app/actions";
import { CollectionSelect } from "@/components/collection-select";
import type {
  Answer,
  AnswerSource,
  AskSource,
  Collection,
} from "@/lib/api";
import { formatDuration, watchUrl } from "@/lib/format";

const CHOICES: { value: AskSource; name: string; hint: string }[] = [
  {
    value: "transcripts",
    name: "Transcripts",
    hint: "What's said in your videos, with links to the moments.",
  },
  {
    value: "descriptions",
    name: "Titles and descriptions",
    hint: "What your videos are about. Works for every video.",
  },
];

export function AskBox({
  hasTranscripts,
  collections,
}: {
  hasTranscripts: boolean;
  collections: Collection[];
}) {
  const [state, action, pending] = useActionState(ask, {});
  const [collection, setCollection] = useState("");
  const [source, setSource] = useState<AskSource>(
    hasTranscripts ? "transcripts" : "descriptions",
  );

  return (
    <>
      <form action={action}>
        <label htmlFor="question" className="text-sm font-medium">
          Ask about your videos
        </label>
        <div className="mt-1.5 flex gap-3">
          <input
            id="question"
            name="question"
            // A form empties itself once it's sent, so put the text back.
            defaultValue={state.question}
            required
            maxLength={500}
            autoComplete="off"
            placeholder="What did they say about saving money?"
            className="w-full min-w-0 flex-1 rounded-md border border-line bg-panel px-3 py-2.5 text-base placeholder:text-muted"
          />
          <button
            disabled={pending}
            className="rounded-md bg-accent px-5 py-2.5 font-medium text-on-accent disabled:opacity-60"
          >
            Ask
          </button>
        </div>
        <input type="hidden" name="source" value={source} />
        <input type="hidden" name="collection" value={collection} />
      </form>
      {/* Outside the form, as sending that would reset the choice. */}
      <fieldset className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        <legend className="sr-only">Where to look</legend>
        {CHOICES.map(({ value, name }) => (
          <label key={value} className="flex items-center gap-2 py-1">
            <input
              type="radio"
              name="look-in"
              checked={source === value}
              onChange={() => setSource(value)}
              className="accent-accent"
            />
            {name}
          </label>
        ))}
        <CollectionSelect
          name="ask-in"
          collections={collections}
          value={collection}
          onChange={setCollection}
        />
      </fieldset>
      <p className="mt-1 text-sm text-muted">
        {source === "transcripts" && !hasTranscripts
          ? "You have no transcripts yet. Get them on the Videos page."
          : CHOICES.find(({ value }) => value === source)?.hint}
      </p>
      <div role="status" className="mt-8 max-w-3xl">
        {pending ? (
          <p className="text-muted">Looking through your videos…</p>
        ) : state.error ? (
          <p className="text-danger">{state.error}</p>
        ) : (
          state.answer && (
            <Answered
              question={state.question ?? ""}
              source={state.source ?? "transcripts"}
              answer={state.answer}
            />
          )
        )}
      </div>
    </>
  );
}

function Answered({
  question,
  source,
  answer: { parts, sources },
}: {
  question: string;
  source: AskSource;
  answer: Answer;
}) {
  if (parts.length === 0) {
    return (
      <p>
        {source === "transcripts"
          ? "Your transcripts don’t seem to answer that. Try asking in other words, look in titles and descriptions, or "
          : "Your videos’ titles and descriptions don’t seem to answer that. Try asking in other words, look in transcripts, or "}
        <Link
          href={`/search?${new URLSearchParams({ q: question.slice(0, 200) })}`}
          className="underline"
        >
          search for it
        </Link>
        .
      </p>
    );
  }

  return (
    <>
      <h1 className="text-xl font-semibold tracking-tight break-words">
        {question}
      </h1>
      <p className="mt-3 leading-relaxed break-words whitespace-pre-line">
        {parts.map((part, index) => (
          <span key={index}>
            {part.text}
            {part.sources.map((number) => (
              <a
                key={number}
                href={sourceUrl(sources[number - 1])}
                target="_blank"
                rel="noreferrer"
                aria-label={`Source ${number}: ${sources[number - 1].video_title}`}
                className="mx-0.5 rounded bg-panel px-1.5 py-0.5 text-xs text-accent tabular-nums hover:underline"
              >
                {number}
              </a>
            ))}
          </span>
        ))}
      </p>
      <h2 className="mt-8 font-semibold">Where this comes from</h2>
      <ol className="mt-3 space-y-4">
        {sources.map((source, index) => (
          <li key={index} className="flex gap-3 text-sm">
            <span className="w-5 shrink-0 text-right text-muted tabular-nums">
              {index + 1}
            </span>
            <Source source={source} />
          </li>
        ))}
      </ol>
      <p className="mt-8 text-sm text-muted">
        Written by AI, which can get things wrong. Check the videos above
        before relying on it.
      </p>
    </>
  );
}

const sourceUrl = (source: AnswerSource) =>
  watchUrl(source.youtube_video_id, source.start_seconds);

function Source({ source }: { source: AnswerSource }) {
  const { start_seconds: moment, spoken, text } = source;

  return (
    <div className="min-w-0 break-words">
      <a
        href={sourceUrl(source)}
        target="_blank"
        rel="noreferrer"
        className="font-medium hover:underline"
      >
        {source.video_title}
        {moment !== null && (
          <span className="text-accent"> at {formatDuration(moment)}</span>
        )}
      </a>
      <p className="text-muted">{source.channel_title}</p>
      {text && (
        <p className="mt-1">
          {spoken ? `“${text}”` : `In description: ${text}`}
        </p>
      )}
      {spoken && (
        <Link
          href={`/videos/${source.video_id}${moment !== null ? `?at=${moment}` : ""}`}
          aria-label={`Transcript of ${source.video_title}`}
          className="mt-1 inline-block rounded text-muted hover:text-ink hover:underline"
        >
          Transcript
        </Link>
      )}
    </div>
  );
}
