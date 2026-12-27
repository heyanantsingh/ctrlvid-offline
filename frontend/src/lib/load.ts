import "server-only";

import { redirect } from "next/navigation";

import { api, ApiError, type SetupStatus } from "@/lib/api";

type Loaded<T> = { data: T } | { error: ApiError };

/** Fetch data for a page, sending logged-out visitors to log in. */
export async function load<T>(path: string): Promise<Loaded<T>> {
  try {
    return { data: await api<T>(path) };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/login");
    return { error };
  }
}

/** Whether there's an account yet. Works without being logged in. */
export const getSetup = () => load<SetupStatus>("/setup");
