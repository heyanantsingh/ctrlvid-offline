import type { Collection } from "@/lib/api";

/** Chooses between all videos and one collection, as part of a form. */
export function CollectionSelect({
  collections,
  name,
  ...value
}: {
  collections: Collection[];
  name: string;
} & (
  | { defaultValue: string }
  | { value: string; onChange: (id: string) => void }
)) {
  if (collections.length === 0) return null;

  return (
    <label className="flex min-w-0 items-center gap-2">
      Look in
      <select
        name={name}
        {...("onChange" in value
          ? {
              value: value.value,
              onChange: (event) => value.onChange(event.target.value),
            }
          : value)}
        className="min-w-0 max-w-60 rounded-md border border-line bg-panel px-2 py-1.5"
      >
        <option value="">All videos</option>
        {collections.map((collection) => (
          <option key={collection.id} value={collection.id}>
            {collection.name}
          </option>
        ))}
      </select>
    </label>
  );
}
