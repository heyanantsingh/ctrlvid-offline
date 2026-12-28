import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { LoadError } from "@/components/load-error";
import { LoginForm } from "@/components/login-form";
import { getSetup } from "@/lib/load";

export const metadata: Metadata = { title: "Log in" };

export default function LoginPage() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center px-5 py-12">
      <h1 className="text-3xl font-semibold tracking-tight">CtrlVid</h1>
      <p className="mt-2 mb-8 text-muted">Log in to open your library.</p>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Login />
      </Suspense>
      <p className="mt-6 text-sm text-muted">
        By logging in you agree to the{" "}
        <Link href="/privacy" className="underline">
          privacy and terms
        </Link>
        .
      </p>
    </main>
  );
}

async function Login() {
  const setup = await getSetup();
  if ("error" in setup) return <LoadError message={setup.error.message} />;
  if (!setup.data.has_account) redirect("/welcome");
  return <LoginForm />;
}
