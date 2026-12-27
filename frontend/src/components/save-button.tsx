"use client";

import { useOptimistic, useState, useTransition } from "react";

import { removeVideo, saveVideo } from "@/app/actions";
import type { CatalogVideo } from "@/lib/api";

export function SaveButton({
  video: { id, title, saved, collection_ids },
}: {
  video: CatalogVideo;
}) {
  // Undo is only offered right after saving. A video that was already saved
  // may be in the library for no other reason, so removing it here could
  // make it disappear for good. The Videos page does that, and asks first.
  // The same goes for a video since added to a collection.
  const [justSaved, setJustSaved] = useState(false);
  const [shown, setShown] = useOptimistic(saved);
  const [error, setError] = useState<string>();
  const [pending, startTransition] = useTransition();

  function toggle() {
    if (pending) return;
    setJustSaved(true);
    startTransition(async () => {
      setShown(!saved);
      setError((await (saved ? removeVideo(id) : saveVideo(id))).error);
    });
  }

  return (
    <span className="flex flex-wrap items-center text-sm">
      <span role="status" className={shown ? "px-1.5 py-1 text-accent" : ""}>
        {shown && "Saved"}
      </span>
      {(!shown || (justSaved && collection_ids.length === 0)) && (
        <button
          type="button"
          // Not "disabled", which would take keyboard focus away.
          aria-disabled={pending}
          onClick={toggle}
          aria-label={shown ? `Undo saving ${title}` : `Save ${title}`}
          className="rounded px-1.5 py-1 text-muted hover:text-ink hover:underline aria-disabled:opacity-60"
        >
          {shown ? "Undo" : "Save"}
        </button>
      )}
      {error && (
        <span role="alert" className="px-1.5 text-danger">
          {error}
        </span>
      )}
    </span>
  );
}
