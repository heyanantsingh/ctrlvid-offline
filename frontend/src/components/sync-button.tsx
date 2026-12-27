"use client";

import { useState, useTransition } from "react";

import { syncChannel } from "@/app/actions";

export function SyncButton({ id, title }: { id: number; title: string }) {
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();

  return (
    <>
      <button
        type="button"
        disabled={pending}
        aria-label={`Check ${title} for new videos`}
        onClick={() =>
          startTransition(async () => setError((await syncChannel(id)).error))
        }
        className="rounded px-1.5 py-1 text-sm hover:underline disabled:opacity-60"
      >
        Check for new
      </button>
      {error && (
        <span role="alert" className="text-sm text-danger">
          {error}
        </span>
      )}
    </>
  );
}
