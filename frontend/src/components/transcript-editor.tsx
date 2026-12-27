"use client";

import { type ReactNode, useId, useRef, useState, useTransition } from "react";

import { removeTranscript, saveTranscript } from "@/app/actions";
import { RemoveButton } from "@/components/remove-button";

// Next.js refuses more than 1 MB per request. A 3-hour video needs about 200 KB.
const MAX_BYTES = 900_000;

export function TranscriptEditor({
  videoId,
  title,
  hasTranscript,
  automatic,
  busy,
}: {
  videoId: number;
  title: string;
  hasTranscript: boolean;
  /** Controls for having AI write it, if it can. */
  automatic: ReactNode;
  /** Whether AI is on it, so those controls should stay in view. */
  busy: boolean;
}) {
  const [replacing, setReplacing] = useState(false);

  if (hasTranscript && !replacing) {
    return (
      <>
        {busy && <div className="mb-2">{automatic}</div>}
        <div className="-ml-1.5 flex flex-wrap items-center gap-1">
          <button
            type="button"
            onClick={() => setReplacing(true)}
            className="rounded px-1.5 py-1 text-sm text-muted hover:underline"
          >
            Replace
          </button>
          <RemoveButton
            verb="Delete"
            title={`the transcript of ${title}`}
            note="The video stays."
            action={removeTranscript.bind(null, videoId)}
          />
        </div>
      </>
    );
  }

  const cancel = hasTranscript ? () => setReplacing(false) : undefined;
  const form = (
    <TranscriptForm
      videoId={videoId}
      onSaved={() => setReplacing(false)}
      onCancel={automatic ? undefined : cancel}
    />
  );
  if (!automatic) return form;

  return (
    <>
      {automatic}
      <details className="mt-6">
        <summary className="w-fit cursor-pointer text-sm text-muted hover:text-ink">
          Or paste one yourself
        </summary>
        <div className="mt-3">{form}</div>
      </details>
      {cancel && (
        <button
          type="button"
          onClick={cancel}
          className="mt-3 text-sm text-muted hover:text-ink"
        >
          Cancel
        </button>
      )}
    </>
  );
}

function TranscriptForm({
  videoId,
  onSaved,
  onCancel,
}: {
  videoId: number;
  onSaved: () => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const picker = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();

  async function readFile(file: File) {
    if (file.size > MAX_BYTES) {
      setError("That file is too big to be a transcript.");
      return;
    }
    try {
      const bytes = await file.arrayBuffer();
      setText(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
      setError(undefined);
    } catch {
      setError("That file isn't plain text. Try an .srt, .vtt or .txt file.");
    }
  }

  function save() {
    if (pending) return;
    if (!text.trim()) {
      setError("Paste a transcript or choose a file first.");
      return;
    }
    if (new Blob([text]).size > MAX_BYTES) {
      setError("That's too long to be a transcript.");
      return;
    }
    startTransition(async () => {
      const result = await saveTranscript(videoId, text);
      setError(result.error);
      if (result.error) return;
      setText("");
      onSaved();
    });
  }

  return (
    <form
      className="max-w-3xl"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <label htmlFor={id} className="text-sm font-medium">
        {onCancel ? "New transcript" : "Add a transcript"}
      </label>
      <p id={`${id}-help`} className="mt-0.5 text-sm text-muted">
        On YouTube, open the video&rsquo;s description, choose &ldquo;Show
        transcript&rdquo;, copy all of it and paste it here. Subtitle files
        (.srt, .vtt, .sbv) and plain text work too.
      </p>
      <textarea
        id={id}
        rows={8}
        value={text}
        onChange={(event) => setText(event.target.value)}
        aria-describedby={`${id}-help`}
        placeholder={"0:00\nWelcome back\n0:04\nToday we're cooking…"}
        className="mt-2 w-full rounded-md border border-line bg-panel px-3 py-2.5 text-base placeholder:text-muted"
      />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <button
          aria-disabled={pending}
          className="rounded-md bg-accent px-5 py-2 font-medium text-on-accent aria-disabled:opacity-60"
        >
          {pending ? "Saving…" : "Save transcript"}
        </button>
        <button
          type="button"
          onClick={() => picker.current?.click()}
          className="rounded-md border border-line px-4 py-2 font-medium hover:bg-panel"
        >
          Choose a file
        </button>
        <input
          ref={picker}
          type="file"
          accept=".srt,.vtt,.sbv,.txt,text/plain"
          aria-label="Transcript file"
          className="hidden"
          onChange={(event) => {
            const file = event.target.files?.[0];
            // Lets the same file be chosen again after changing it.
            event.target.value = "";
            if (file) readFile(file);
          }}
        />
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="rounded-md px-3 py-2 text-muted hover:text-ink"
          >
            Cancel
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {error}
        </p>
      )}
    </form>
  );
}
