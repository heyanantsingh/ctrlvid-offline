"use client";

import {
  useId,
  useLayoutEffect,
  useOptimistic,
  useRef,
  useState,
  useTransition,
} from "react";

import {
  addToCollection,
  createCollection,
  removeFromCollection,
} from "@/app/actions";
import { NameForm } from "@/components/name-form";
import type { CatalogVideo, Collection } from "@/lib/api";

export function CollectionPicker({
  video,
  collections,
}: {
  video: CatalogVideo;
  collections: Collection[];
}) {
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string>();
  const [, startTransition] = useTransition();
  const [chosen, choose] = useOptimistic(
    video.collection_ids,
    (ids, { id, on }: { id: number; on: boolean }) =>
      on ? [...ids, id] : ids.filter((other) => other !== id),
  );

  // Next.js hides pages you leave instead of removing them. Without this,
  // the dialog would still be open on coming back.
  useLayoutEffect(() => {
    const element = dialog.current;
    return () => element?.close();
  }, []);

  function toggle(id: number, on: boolean) {
    startTransition(async () => {
      choose({ id, on });
      const result = await (on
        ? addToCollection(id, video.id)
        : removeFromCollection(id, video.id));
      setError(result.error);
    });
  }

  const names = collections
    .filter(({ id }) => chosen.includes(id))
    .map(({ name }) => name)
    .join(", ");

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setError(undefined);
          setOpen(true);
          dialog.current?.showModal();
        }}
        aria-haspopup="dialog"
        aria-label={
          names
            ? `Change collections for ${video.title}, now in ${names}`
            : `Add ${video.title} to a collection`
        }
        className="max-w-full truncate rounded px-1.5 py-1 text-sm text-muted hover:text-ink hover:underline"
      >
        {names ? `In ${names}` : "Add to collection"}
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={titleId}
        onClose={() => setOpen(false)}
        // Only the backdrop is outside the padding-free dialog's children.
        onClick={(event) => {
          if (event.target === event.currentTarget) dialog.current?.close();
        }}
        className="m-auto w-[calc(100%-2.5rem)] max-w-md rounded-lg border border-line bg-page text-ink backdrop:bg-black/60"
      >
        {open && (
          <div className="p-5">
            <h2 id={titleId} className="text-lg font-semibold">
              Collections
            </h2>
            <p className="mt-0.5 line-clamp-2 text-sm text-muted">
              {video.title}
            </p>
            {collections.length > 0 && (
              <ul className="-mx-1 mt-4 max-h-64 overflow-y-auto px-1">
                {collections.map(({ id, name }) => (
                  <li key={id}>
                    <label className="flex cursor-pointer items-center gap-3 rounded py-2">
                      <input
                        type="checkbox"
                        checked={chosen.includes(id)}
                        onChange={(event) => toggle(id, event.target.checked)}
                        className="size-4.5 shrink-0 accent-accent"
                      />
                      <span className="min-w-0 break-words">{name}</span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
            {error && (
              <p role="alert" className="mt-2 text-sm text-danger">
                {error}
              </p>
            )}
            <div className="mt-4">
              <NameForm
                label="New collection"
                submitLabel="Create"
                action={(name) => createCollection(name, video.id)}
              />
            </div>
            {!video.saved && (
              <p className="mt-3 text-sm text-muted">
                Adding this video also saves it to Videos.
              </p>
            )}
            <div className="mt-5 flex justify-end">
              <button
                type="button"
                onClick={() => dialog.current?.close()}
                className="rounded-md border border-line px-4 py-2 font-medium hover:bg-panel"
              >
                Done
              </button>
            </div>
          </div>
        )}
      </dialog>
    </>
  );
}
