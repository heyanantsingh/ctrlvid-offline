import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Credit, Out, SOURCE } from "@/components/credit";

export const metadata: Metadata = { title: "Privacy and terms" };

export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-3xl px-5 pb-16">
      <header className="py-5">
        <Link href="/" className="rounded text-xl font-semibold tracking-tight">
          CtrlVid
        </Link>
      </header>
      <main>
        <h1 className="mt-8 text-4xl font-semibold tracking-tight">
          Privacy and terms
        </h1>
        <p className="mt-3 text-muted">
          In short: your library stays on the computer CtrlVid runs on, and
          the services you use get only what they need.
        </p>

        <Part title="What is kept, and where">
          <p>
            Your email address and a scrambled form of your password, only to
            log in. The videos you save and channels you follow, with their
            titles, descriptions, pictures and other public details. Your
            transcripts, collections, settings and keys. All of it is on the
            computer CtrlVid runs on.
          </p>
          <p>
            One cookie keeps you logged in, for a day. There are no ads, and
            nothing counts visits or reports anything to whoever made CtrlVid.
            If someone else runs this copy, they could read what’s in it.
          </p>
        </Part>

        <Part title="Who gets what">
          <ul className="list-disc space-y-3 pl-5 marker:text-muted">
            <li>
              <b>YouTube</b> is asked about the videos and channels you save or
              look for, and their pictures come from there. CtrlVid uses YouTube
              API Services for this.{" "}
              <Out href="https://policies.google.com/privacy">
                Google’s Privacy Policy
              </Out>{" "}
              applies.
            </li>
            <li>
              <b>Google Gemini</b>, only if you add a key: the links of videos
              you want transcripts for, your questions, and the transcripts or
              descriptions needed to answer them. With a free key, Google may
              use these to improve its products, and people may read them. So
              don’t put anything private in a question or a pasted transcript.{" "}
              <Out href="https://aistudio.google.com/docs/terms">
                Gemini’s terms
              </Out>
            </li>
            <li>
              <b>Groq</b>, or another service you choose, only if you add a key: your
              questions, and the parts
              of your library that match them.{" "}
              <Out href="https://console.groq.com/docs/legal/services-agreement">
                Groq’s terms
              </Out>
            </li>
          </ul>
        </Part>

        <Part title="How to delete it">
          <p>
            <Link href="/settings" className="underline">
              Settings
            </Link>{" "}
            has a button that deletes your account and everything in it. You can
            also remove single videos, transcripts and keys. It’s gone right away,
            except from copies of the database someone made, and
            nothing changes on YouTube itself. What Gemini or Groq already got
            is up to them. You can delete a key on the site where you made it.
          </p>
          <p>
            Details that come from YouTube are looked up again while they’re
            less than 30 days old, whenever CtrlVid is running and has a key.
          </p>
        </Part>

        <Part title="Terms">
          <ul className="list-disc space-y-3 pl-5 marker:text-muted">
            <li>
              By using CtrlVid you agree to be bound by{" "}
              <Out href="https://www.youtube.com/t/terms">
                YouTube’s Terms of Service
              </Out>
              .
            </li>
            <li>You have to be 18 or older.</li>
            <li>
              Your keys are yours. You agree to the terms of each service when
              you make one, and what you do with it is up to you. Google says
              Gemini is for professional or business purposes and not for
              consumer use, and Groq says something similar. In the EU, Norway,
              Iceland, Liechtenstein, Switzerland and the UK, apps for others
              may only use Gemini with a paid key.
            </li>
            <li>
              AI makes mistakes. Transcripts can contain misheard words, and
              answers can be wrong. Check the video before relying on one.
            </li>
            <li>
              CtrlVid is free and comes without any guarantee, under the{" "}
              <Out href={`${SOURCE}/blob/main/LICENSE`}>MIT licence</Out>.
            </li>
          </ul>
        </Part>

        <Part title="Questions">
          <p>
            Ask them on the <Out href={`${SOURCE}/issues`}>project’s page</Out>
            . Everyone can read what’s there, so leave out anything private.
          </p>
        </Part>
      </main>
      <Credit />
    </div>
  );
}

const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="mt-10 space-y-3">
    <h2 className="text-xl font-semibold">{title}</h2>
    {children}
  </section>
);
