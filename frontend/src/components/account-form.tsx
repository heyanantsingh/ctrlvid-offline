"use client";

import { useActionState } from "react";

import { createAccount } from "@/app/actions";

const field =
  "mt-1.5 block w-full rounded-md border border-line bg-panel px-3 py-2.5 text-base";

export function AccountForm() {
  const [state, action, pending] = useActionState(createAccount, {});

  return (
    <form action={action} className="space-y-5">
      <label className="block text-sm font-medium">
        Email
        <input
          name="email"
          type="email"
          autoComplete="username"
          required
          maxLength={320}
          defaultValue={state.email}
          className={field}
        />
      </label>
      <label className="block text-sm font-medium">
        Password
        <span className="font-normal text-muted"> (8 characters or more)</span>
        <input
          name="password"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          className={field}
        />
      </label>
      <label className="block text-sm font-medium">
        Repeat password
        <input
          name="repeated"
          type="password"
          autoComplete="new-password"
          required
          className={field}
        />
      </label>
      <p role="alert" className="text-sm text-danger empty:hidden">
        {state.error}
      </p>
      <button
        disabled={pending}
        className="w-full rounded-md bg-accent px-4 py-2.5 font-medium text-on-accent disabled:opacity-60"
      >
        {pending ? "Creating…" : "Create account"}
      </button>
    </form>
  );
}
