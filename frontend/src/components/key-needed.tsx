import Link from "next/link";

import type { ApiKeys } from "@/lib/api";
import { load } from "@/lib/load";

/** Points to the settings until there's a YouTube key. */
export async function KeyNeeded() {
  const result = await load<ApiKeys>("/setup/keys");
  if (
    "error" in result ||
    result.data.keys.some(({ name, is_set }) => name === "youtube" && is_set)
  ) {
    return null;
  }

  return (
    <div className="mb-8 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg bg-panel px-4 py-3">
      <p className="flex-1 basis-64">
        Following channels needs a free YouTube key. It takes a few minutes,
        once. Everything else works without it.
      </p>
      <Link
        href="/settings"
        className="rounded-md bg-accent px-4 py-2 font-medium text-on-accent"
      >
        Add a key
      </Link>
    </div>
  );
}
