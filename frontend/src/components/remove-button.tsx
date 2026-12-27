"use client";

import { useState, useTransition } from "react";

const button = "rounded px-1.5 py-1 text-sm hover:underline disabled:opacity-60";

export function RemoveButton({
  title,
  verb = "Remove",
  note,
  action,
}: {
  title: string;
  verb?: "Remove" | "Delete";
  /** What is kept, shown while asking to confirm. */
  note?: string;
  action: () => Promise<{ error?: string }>;
}) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();

  function remove() {
    startTransition(async () => {
      const result = await action();
      setError(result.error);
    });
  }

  if (!confirming) {
    return (
      <button
        type="button"
        onClick={() => setConfirming(true)}
        aria-label={`${verb} ${title}`}
        className={`${button} text-muted`}
      >
        {verb}
      </button>
    );
  }

  return (
    <span className="flex flex-wrap items-center gap-1">
      {note && <span className="px-1.5 text-sm text-muted">{note}</span>}
      <button
        type="button"
        autoFocus
        disabled={pending}
        onClick={remove}
        aria-label={`Yes, ${verb.toLowerCase()} ${title}`}
        className={`${button} text-danger`}
      >
        {pending
          ? `${verb.slice(0, -1)}ing…`
          : `Yes, ${verb.toLowerCase()}`}
      </button>
      <button
        type="button"
        disabled={pending}
        onClick={() => {
          setConfirming(false);
          setError(undefined);
        }}
        className={`${button} text-muted`}
      >
        Keep
      </button>
      {error && (
        <span role="alert" className="text-sm text-danger">
          {error}
        </span>
      )}
    </span>
  );
}
