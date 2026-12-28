"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState, useTransition } from "react";

import { ask } from "@/app/actions";
import { CollectionSelect } from "@/components/collection-select";
import type {
  Answer,
  AnswerSource,
  AskSource,
  Collection,
  Exchange,
} from "@/lib/api";
import { formatDuration, watchUrl } from "@/lib/format";

/** How much of a conversation the next question goes by. */
const MAX_EARLIER = 4;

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

type Asked = { question: string; source: AskSource; answer: Answer };

/** What the server needs to know about an earlier question. */
const summarize = ({ question, answer }: Asked): Exchange => ({
  question,
  answer: answer.parts
    .map((part) => part.text)
    .join("")
    .slice(0, 2000),
  video_titles: [...new Set(answer.sources.map((one) => one.video_title))],
});

export function AskBox({
  hasTranscripts,
  collections,
}: {
  hasTranscripts: boolean;
  collections: Collection[];
}) {
  const id = useId();
  const latest = useRef<HTMLLIElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [question, setQuestion] = useState("");
  const [collection, setCollection] = useState("");
  const [source, setSource] = useState<AskSource>(
    hasTranscripts ? "transcripts" : "descriptions",
  );
  /** The conversation so far, oldest first. */
  const [asked, setAsked] = useState<Asked[]>([]);
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();
  const following = asked.length > 0;

  // The form is below the answers, so a new one starts out of sight.
  useEffect(() => {
    if (asked.length > 1) latest.current?.scrollIntoView();
  }, [asked.length]);

  function send() {
    const wanted = question.trim();
    if (pending || !wanted) return;
    startTransition(async () => {
      const result = await ask(
        wanted,
        source,
        Number(collection) || null,
        asked.slice(-MAX_EARLIER).map(summarize),
      );
      if ("error" in result) return setError(result.error);
      setError(undefined);
      setAsked([...asked, { question: wanted, source, answer: result.answer }]);
      setQuestion("");
    });
  }

  function startOver() {
    setAsked([]);
    setError(undefined);
    setQuestion("");
    input.current?.focus();
  }

  return (
    <>
      <ol className="max-w-3xl">
        {asked.map((one, index) => (
          <li
            key={index}
            ref={index === asked.length - 1 ? latest : undefined}
            className="mb-10 scroll-mt-6 border-b border-line pb-10"
          >
            <Answered {...one} latest={index === asked.length - 1} />
          </li>
        ))}
      </ol>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <div className="flex flex-wrap items-baseline justify-between gap-x-4">
          <label htmlFor={id} className="text-sm font-medium">
            {following ? "Ask more about this" : "Ask about your videos"}
          </label>
          {following && !pending && (
            <button
              type="button"
              onClick={startOver}
              className="rounded text-sm text-muted hover:text-ink hover:underline"
            >
              Start over
            </button>
          )}
        </div>
        <div className="mt-1.5 flex gap-3">
          <input
            ref={input}
            id={id}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            required
            maxLength={500}
            autoComplete="off"
            placeholder={
              following
                ? "Why do they say that?"
                : "What did they say about saving money?"
            }
            className="w-full min-w-0 flex-1 rounded-md border border-line bg-panel px-3 py-2.5 text-base placeholder:text-muted"
          />
          <button
            aria-disabled={pending}
            className="rounded-md bg-accent px-5 py-2.5 font-medium text-on-accent aria-disabled:opacity-60"
          >
            Ask
          </button>
        </div>
        <fieldset className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
          <legend className="sr-only">Where to look</legend>
          {CHOICES.map(({ value, name }) => (
            <label key={value} className="flex items-center gap-2 py-1">
              <input
                type="radio"
                name={`${id}-where`}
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
      </form>
      <p className="mt-1 text-sm text-muted">
        {source === "transcripts" && !hasTranscripts
          ? "You have no transcripts yet. Get them on the Videos page."
          : CHOICES.find(({ value }) => value === source)?.hint}
      </p>
      <div role="status" className="mt-6 max-w-3xl">
        {pending ? (
          <p className="text-muted">
            Going through your videos. This can take a while…
          </p>
        ) : (
          error && <p className="text-danger">{error}</p>
        )}
      </div>
    </>
  );
}

function Answered({
  question,
  source,
  answer: { parts, sources },
  latest,
}: Asked & { latest: boolean }) {
  const title = (
    <h1 className="text-xl font-semibold tracking-tight break-words">
      {question}
    </h1>
  );
  if (parts.length === 0) {
    return (
      <>
        {title}
        <p className="mt-3">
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
      </>
    );
  }

  return (
    <>
      {title}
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
      <details open={latest} className="mt-8">
        <summary className="w-fit cursor-pointer font-semibold">
          Where this comes from
        </summary>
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
      </details>
      <p className="mt-6 text-sm text-muted">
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
