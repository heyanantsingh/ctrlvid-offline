import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { AccountForm } from "@/components/account-form";
import { LoadError } from "@/components/load-error";
import { getSetup } from "@/lib/load";

export const metadata: Metadata = { title: "Welcome" };

export default function WelcomePage() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col justify-center px-5 py-12">
      <h1 className="text-3xl font-semibold tracking-tight">
        Welcome to CtrlVid
      </h1>
      <p className="mt-3 text-muted">
        Save the YouTube videos and channels you care about, then find the
        moment something was said, or ask a question about it.
      </p>
      <Suspense fallback={<p className="mt-8 text-muted">Loading…</p>}>
        <FirstAccount />
      </Suspense>
    </main>
  );
}

async function FirstAccount() {
  const setup = await getSetup();
  if ("error" in setup) return <LoadError message={setup.error.message} />;
  // Goes on to the login page if needed.
  if (setup.data.has_account) redirect("/");

  return (
    <>
      <h2 className="mt-10 mb-5 text-lg font-semibold">Create your account</h2>
      <AccountForm />
      <p className="mt-5 text-sm text-muted">
        The account is only for this copy of CtrlVid. It and your library are
        kept on this computer, and no email is ever sent.
      </p>
    </>
  );
}
