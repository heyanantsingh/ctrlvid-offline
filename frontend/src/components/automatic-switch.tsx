"use client";

import { useId, useOptimistic, useState, useTransition } from "react";

import { setAutomatic } from "@/app/actions";

/** Turns getting transcripts for new videos on and off. */
export function AutomaticSwitch({
  isOn,
  hasKey,
}: {
  isOn: boolean;
  /** Whether there's a Gemini key, which this can't do without. */
  hasKey: boolean;
}) {
  const id = useId();
  const [error, setError] = useState<string>();
  const [shown, setShown] = useOptimistic(isOn && hasKey);
  const [, startTransition] = useTransition();

  return (
    <section className="mt-14">
      <h2 className="text-2xl font-semibold tracking-tight">
        Automatic transcripts
      </h2>
      <label
        className={`mt-4 flex w-fit items-center gap-3 font-medium ${hasKey ? "cursor-pointer" : "text-muted"}`}
      >
        <input
          type="checkbox"
          role="switch"
          checked={shown}
          disabled={!hasKey}
          aria-describedby={id}
          onChange={(event) => {
            const on = event.target.checked;
            startTransition(async () => {
              setShown(on);
              setError((await setAutomatic(on)).error);
            });
          }}
          className="peer sr-only"
        />
        <span
          aria-hidden
          className="flex h-7 w-12 shrink-0 items-center rounded-full border border-line bg-panel p-1 peer-checked:border-accent peer-checked:bg-accent peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent peer-disabled:opacity-50 peer-checked:[&>span]:translate-x-5 peer-checked:[&>span]:bg-on-accent"
        >
          <span className="size-4.5 rounded-full bg-muted transition-transform" />
        </span>
        Get a transcript for every new video you save
      </label>
      <p id={id} className="mt-3 text-muted">
        {hasKey
          ? "When it’s off, you press a button for the ones you want. When it’s on, each new video uses some of your Gemini key’s free daily limit. Music is left out, and videos you already have don’t change."
          : "This needs a Gemini key. Add one above first."}
      </p>
      {error && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {error}
        </p>
      )}
    </section>
  );
}
