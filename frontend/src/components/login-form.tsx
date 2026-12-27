"use client";

import { useActionState } from "react";

import { login } from "@/app/actions";

const field =
  "mt-1.5 block w-full rounded-md border border-line bg-panel px-3 py-2.5 text-base";

export function LoginForm() {
  const [state, action, pending] = useActionState(login, {});

  return (
    <form action={action} className="space-y-5">
      <label className="block text-sm font-medium">
        Email
        <input
          name="email"
          type="email"
          autoComplete="username"
          required
          defaultValue={state.email}
          className={field}
        />
      </label>
      <label className="block text-sm font-medium">
        Password
        <input
          name="password"
          type="password"
          autoComplete="current-password"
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
        {pending ? "Logging in…" : "Log in"}
      </button>
    </form>
  );
}
