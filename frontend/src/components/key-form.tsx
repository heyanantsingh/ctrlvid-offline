"use client";

import { useId, useState, useTransition } from "react";

import { saveKey } from "@/app/actions";
import type { ApiKeyName } from "@/lib/api";

/** Takes a key for a service. Keeps what's typed if it isn't accepted. */
export function KeyForm({
  name,
  service,
}: {
  name: ApiKeyName;
  service: string;
}) {
  const id = useId();
  const [key, setKey] = useState("");
  const [result, setResult] = useState<{ error?: string }>();
  const [pending, startTransition] = useTransition();

  function save() {
    if (pending) return;
    startTransition(async () => {
      const saved = await saveKey(name, key);
      setResult(saved);
      if (!saved.error) setKey("");
    });
  }

  return (
    <form
      className="mt-4"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <label htmlFor={id} className="text-sm font-medium">
        Your {service} key
      </label>
      <div className="mt-1.5 flex flex-wrap gap-2">
        {/* Has no name, so it can't end up in the address before this runs. */}
        <input
          id={id}
          value={key}
          onChange={(event) => setKey(event.target.value)}
          required
          maxLength={500}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={!!result?.error}
          className="min-w-0 flex-1 basis-60 rounded-md border border-line bg-panel px-3 py-2 text-base"
        />
        <button
          aria-disabled={pending}
          className="rounded-md bg-accent px-4 py-2 font-medium text-on-accent aria-disabled:opacity-60"
        >
          {pending ? "Checking…" : "Check and save"}
        </button>
      </div>
      {!pending && result && (
        <p
          role={result.error ? "alert" : "status"}
          className={`mt-2 text-sm ${result.error ? "text-danger" : "text-accent"}`}
        >
          {result.error ?? "It works. The new key is in use."}
        </p>
      )}
    </form>
  );
}
