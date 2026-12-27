import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { removeKey } from "@/app/actions";
import { AppShell } from "@/components/app-shell";
import { KeyForm } from "@/components/key-form";
import { LoadError } from "@/components/load-error";
import { RemoveButton } from "@/components/remove-button";
import type { ApiKeyName, ApiKeys } from "@/lib/api";
import { load } from "@/lib/load";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <AppShell current="Settings">
      <Keys />
    </AppShell>
  );
}

async function Keys() {
  const result = await load<ApiKeys>("/setup/keys");
  if ("error" in result) return <LoadError message={result.error.message} />;
  const { keys, ai_service } = result.data;
  const find = (name: ApiKeyName) => keys.find((key) => key.name === name)!;
  const ready = find("youtube").is_set;

  return (
    <div className="max-w-3xl">
      <h1 className="text-2xl font-semibold tracking-tight">Your keys</h1>
      <p className="mt-2 text-muted">
        A key is like a password that lets CtrlVid use a service for you. You
        only need the first one. Each is free to make, stays on this computer,
        and is only sent to its own service.
      </p>

      <Service
        title="YouTube"
        need="Needed"
        status={find("youtube")}
        does="Looks up the videos and channels you add. Free for thousands of videos a day."
      >
        <li>
          Open <Out href="https://console.cloud.google.com/projectcreate" />,
          log in with any Google account, and create a project. Its name
          doesn’t matter.
        </li>
        <li>
          Open{" "}
          <Out href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" />{" "}
          and press Enable. This turns on YouTube for your project.
        </li>
        <li>
          Open <Out href="https://console.cloud.google.com/apis/credentials" />
          , press Create credentials, then API key. If you’re asked what the
          key may be used for, choose YouTube Data API v3.
        </li>
        <li>Copy the key and paste it here.</li>
      </Service>

      <Service
        title="Google Gemini"
        need="Optional"
        status={find("gemini")}
        does="Writes down what’s said in your videos, and answers your questions on the Ask page. Free up to a daily limit, then it goes on the next day."
        note="Google gets the links of those videos, your questions, and the parts of your library that match them. With a free key, Google may use these to improve its products."
      >
        <li>
          Open <Out href="https://aistudio.google.com/apikey" />, log in with
          your Google account, and create a key.
        </li>
        <li>Copy the key and paste it here.</li>
      </Service>

      <Service
        title={ai_service || "Another AI service"}
        need="Optional"
        status={find("ai")}
        does="Answers questions on the Ask page instead of Gemini, which then only steps in when this one has reached its limit."
        note="It gets your questions, and the parts of your library that match them."
      >
        <li>
          {ai_service === "Groq" ? (
            <>
              Open <Out href="https://console.groq.com/keys" />, log in, and
              create a key.
            </>
          ) : (
            <>Create a key on that service’s website.</>
          )}
        </li>
        <li>Copy the key and paste it here.</li>
      </Service>

      {ready && (
        <Link
          href="/"
          className="mt-8 inline-block rounded-md bg-accent px-5 py-2.5 font-medium text-on-accent"
        >
          Go to your videos
        </Link>
      )}
    </div>
  );
}

function Service({
  title,
  need,
  status: { name, is_set, is_saved },
  does,
  note,
  children,
}: {
  title: string;
  need: "Needed" | "Optional";
  status: ApiKeys["keys"][number];
  does: string;
  /** What it gets to see. */
  note?: string;
  /** The steps to get a key. */
  children: ReactNode;
}) {
  const steps = (
    <>
      <ol className="mt-4 list-decimal space-y-2 pl-5 marker:text-muted">
        {children}
      </ol>
      <KeyForm name={name} service={title} />
    </>
  );

  return (
    <section
      aria-labelledby={name}
      className="mt-6 rounded-lg border border-line p-5"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id={name} className="text-lg font-semibold">
          {title}
        </h2>
        <span
          className={`text-sm ${is_set || need === "Needed" ? "text-accent" : "text-muted"}`}
        >
          {is_set ? "Key added" : need}
        </span>
      </div>
      <p className="mt-1">{does}</p>
      {note && <p className="mt-2 text-sm text-muted">{note}</p>}
      {is_set ? (
        // Starts closed again after a key is added or replaced.
        <div className="mt-3 flex flex-wrap items-start gap-x-4">
          <details className="min-w-0 flex-1 basis-64">
            <summary className="w-fit cursor-pointer py-1 text-sm text-muted hover:text-ink">
              Use another key
            </summary>
            {steps}
          </details>
          {is_saved ? (
            <RemoveButton
              title={`the ${title} key`}
              action={removeKey.bind(null, name)}
            />
          ) : (
            <span className="py-1 text-sm text-muted">From the .env file</span>
          )}
        </div>
      ) : (
        steps
      )}
    </section>
  );
}

function Out({ href }: { href: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="break-words underline"
    >
      {href.replace("https://", "")}
    </a>
  );
}
