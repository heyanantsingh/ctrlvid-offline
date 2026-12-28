import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { deleteAccount, removeKey } from "@/app/actions";
import { AppShell } from "@/components/app-shell";
import { AutomaticSwitch } from "@/components/automatic-switch";
import { HindiChoice } from "@/components/hindi-choice";
import { KeyForm } from "@/components/key-form";
import { LoadError } from "@/components/load-error";
import { RemoveButton } from "@/components/remove-button";
import type { ApiKeyName, ApiKeys, Preferences } from "@/lib/api";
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
  const [result, preferences] = await Promise.all([
    load<ApiKeys>("/setup/keys"),
    load<Preferences>("/setup/preferences"),
  ]);
  if ("error" in result) return <LoadError message={result.error.message} />;
  if ("error" in preferences) {
    return <LoadError message={preferences.error.message} />;
  }
  const { keys, ai_service } = result.data;
  const find = (name: ApiKeyName) => keys.find((key) => key.name === name)!;
  const ready = keys.some((key) => key.is_set);

  return (
    <div className="max-w-3xl">
      <h1 className="text-2xl font-semibold tracking-tight">Your keys</h1>
      <p className="mt-2">
        You can save videos, search their titles and paste transcripts without
        any key. To have transcripts written for you, or to ask questions, you
        need the first one. To follow channels, you need the second.
      </p>
      <p className="mt-2 text-muted">
        A key is like a password that lets CtrlVid use a service for you. Each
        is free to make, stays on this computer, and is only sent to its own
        service.
      </p>

      <Service
        title="Google Gemini"
        need="For transcripts and Ask"
        status={find("gemini")}
        does="Writes down what’s said in your videos, and answers your questions on the Ask page. Free up to a daily limit, then it goes on the next day."
        note="Google gets the links of those videos, your questions, and the transcripts or descriptions needed to answer them. With a free key, Google may use these to improve its products."
      >
        <li>
          Open <Out href="https://aistudio.google.com/apikey" />, log in with
          your Google account, and create a key.
        </li>
        <li>Copy the key and paste it here.</li>
      </Service>

      <Service
        title="YouTube"
        need="Optional"
        status={find("youtube")}
        does="Lets you follow channels. Also adds descriptions, lengths, dates and view counts to your videos, so you can search and ask about descriptions too. Free for thousands of videos a day."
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
        title={ai_service || "Another AI service"}
        need="Optional"
        status={find("ai")}
        does={
          ai_service === "Groq"
            ? "Answers questions on the Ask page when Gemini has reached its limit. It can’t read whole transcripts, so it goes by the parts that match your question."
            : "Answers questions on the Ask page instead of Gemini, from the parts of your library that match them. Gemini then only steps in when this one has reached its limit."
        }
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
      <AutomaticSwitch
        isOn={preferences.data.automatic_transcripts}
        hasKey={find("gemini").is_set}
      />
      <HindiChoice letters={preferences.data.hindi_letters} />
      <section className="mt-14">
        <h2 className="text-2xl font-semibold tracking-tight">
          Delete everything
        </h2>
        <p className="mt-3 text-muted">
          Your account, videos, transcripts, collections and channels. It’s gone
          right away and can’t be brought back. If nobody else has an account
          here, the keys added on this page are deleted too.
        </p>
        <div className="mt-1 -ml-1.5">
          <RemoveButton
            title="everything"
            verb="Delete"
            note="Really everything?"
            action={deleteAccount}
          />
        </div>
      </section>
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
  need: "For transcripts and Ask" | "Optional";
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
          className={`text-sm ${is_set || need !== "Optional" ? "text-accent" : "text-muted"}`}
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
