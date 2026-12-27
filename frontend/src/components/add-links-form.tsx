"use client";

import { useActionState } from "react";

import type { AddState } from "@/app/actions";

export function AddLinksForm({
  label,
  placeholder,
  action: add,
}: {
  label: string;
  placeholder: string;
  action: (previous: AddState, form: FormData) => Promise<AddState>;
}) {
  const [state, action, pending] = useActionState(add, {});

  return (
    <form action={action}>
      <label htmlFor="links" className="text-sm font-medium">
        {label}
      </label>
      <div className="mt-1.5 flex flex-col gap-3 sm:flex-row sm:items-start">
        <textarea
          id="links"
          name="links"
          rows={2}
          required
          defaultValue={state.links}
          placeholder={placeholder}
          className="min-h-16 w-full flex-1 rounded-md border border-line bg-panel px-3 py-2.5 text-base placeholder:text-muted"
        />
        <button
          disabled={pending}
          className="rounded-md bg-accent px-5 py-2.5 font-medium text-on-accent disabled:opacity-60"
        >
          {pending ? "Adding…" : "Add"}
        </button>
      </div>
      <div role="status" className="mt-2 text-sm">
        {!pending && state.message && (
          <p className={state.failed ? "text-danger" : "text-ink"}>
            {state.message}
          </p>
        )}
        {!pending && !!state.problems?.length && (
          <ul className="mt-1 max-h-40 overflow-y-auto text-muted">
            {state.problems.map((problem, index) => (
              <li key={index} className="break-all">
                {problem}
              </li>
            ))}
          </ul>
        )}
      </div>
    </form>
  );
}
