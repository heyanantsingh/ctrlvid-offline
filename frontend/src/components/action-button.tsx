"use client";

import { type ReactNode, useState, useTransition } from "react";

const styles = {
  main: "rounded-md bg-accent px-4 py-2 font-medium text-on-accent",
  outlined: "rounded-md border border-line px-4 py-2 font-medium hover:bg-panel",
  small: "rounded px-1.5 py-1 text-sm hover:underline",
};

/** Does something on the server, and says so if that fails. */
export function ActionButton({
  action,
  look = "small",
  label,
  children,
}: {
  action: () => Promise<{ error?: string }>;
  look?: keyof typeof styles;
  /** For screen readers, if the text alone doesn't say enough. */
  label?: string;
  children: ReactNode;
}) {
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();

  return (
    <>
      <button
        type="button"
        disabled={pending}
        aria-label={label}
        onClick={() =>
          startTransition(async () => setError((await action()).error))
        }
        className={`${styles[look]} disabled:opacity-60`}
      >
        {children}
      </button>
      {error && (
        <span role="alert" className="text-sm text-danger">
          {error}
        </span>
      )}
    </>
  );
}
