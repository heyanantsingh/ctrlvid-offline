"use client";

import { useId, useState, useTransition } from "react";

/** One text box for naming a collection. Keeps the text if saving fails. */
export function NameForm({
  label,
  initialName = "",
  submitLabel,
  action,
  onSaved,
  onCancel,
}: {
  label: string;
  initialName?: string;
  submitLabel: string;
  action: (name: string) => Promise<{ error?: string }>;
  onSaved?: () => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const [name, setName] = useState(initialName);
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();

  function save() {
    if (pending) return;
    startTransition(async () => {
      const result = await action(name);
      setError(result.error);
      if (result.error) return;
      setName(initialName);
      onSaved?.();
    });
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <div className="mt-1.5 flex flex-wrap gap-2">
        <input
          id={id}
          value={name}
          onChange={(event) => setName(event.target.value)}
          required
          maxLength={120}
          autoComplete="off"
          autoFocus={!!onCancel}
          aria-invalid={!!error}
          className="min-w-0 flex-1 basis-40 rounded-md border border-line bg-panel px-3 py-2 text-base placeholder:text-muted"
        />
        <button
          aria-disabled={pending}
          className="rounded-md bg-accent px-4 py-2 font-medium text-on-accent aria-disabled:opacity-60"
        >
          {submitLabel}
        </button>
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
