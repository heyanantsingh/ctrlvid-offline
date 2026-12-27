"use client";

import { useState } from "react";

import { deleteCollection, renameCollection } from "@/app/actions";
import { NameForm } from "@/components/name-form";
import { RemoveButton } from "@/components/remove-button";

export function CollectionTitle({ id, name }: { id: number; name: string }) {
  const [renaming, setRenaming] = useState(false);

  if (renaming) {
    return (
      <div className="mt-3 max-w-lg">
        <h1 className="sr-only">{name}</h1>
        <NameForm
          label="Collection name"
          initialName={name}
          submitLabel="Save"
          action={(newName) => renameCollection(id, newName)}
          onSaved={() => setRenaming(false)}
          onCancel={() => setRenaming(false)}
        />
      </div>
    );
  }

  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
      <h1 className="min-w-0 text-2xl font-semibold tracking-tight break-words">
        {name}
      </h1>
      <div className="-ml-1.5 flex flex-wrap items-center gap-1">
        <button
          type="button"
          onClick={() => setRenaming(true)}
          className="rounded px-1.5 py-1 text-sm text-muted hover:underline"
        >
          Rename
        </button>
        <RemoveButton
          verb="Delete"
          title={name}
          note="Its videos stay saved."
          action={() => deleteCollection(id)}
        />
      </div>
    </div>
  );
}
