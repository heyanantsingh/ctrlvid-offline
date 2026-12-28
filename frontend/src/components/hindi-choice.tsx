"use client";

import { useId, useOptimistic, useState, useTransition } from "react";

import { setHindiLetters } from "@/app/actions";
import type { HindiLetters } from "@/lib/api";

const LETTERS: { value: HindiLetters; name: string; example: string }[] = [
  {
    value: "english",
    name: "English letters",
    example: "Naya phone kharidne mein koi excitement nahi hai",
  },
  {
    value: "hindi",
    name: "Hindi letters",
    example: "नया फोन खरीदने में कोई एक्साइटमेंट नहीं है",
  },
];

/** Chooses the letters Hindi is written in. */
export function HindiChoice({ letters }: { letters: HindiLetters }) {
  const id = useId();
  const [error, setError] = useState<string>();
  const [shown, setShown] = useOptimistic(letters);
  const [, startTransition] = useTransition();

  return (
    <section className="mt-14">
      <fieldset aria-describedby={id}>
        <legend className="text-2xl font-semibold tracking-tight">
          Hindi in transcripts
        </legend>
        <div className="mt-4 space-y-3">
          {LETTERS.map(({ value, name, example }) => (
            <label
              key={value}
              className="flex w-fit cursor-pointer items-start gap-3"
            >
              <input
                type="radio"
                name={`${id}-letters`}
                checked={shown === value}
                onChange={() =>
                  startTransition(async () => {
                    setShown(value);
                    setError((await setHindiLetters(value)).error);
                  })
                }
                className="mt-1.5 shrink-0 accent-accent"
              />
              <span>
                <span className="font-medium">{name}</span>
                <span className="block text-muted">{example}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <p id={id} className="mt-3 text-muted">
        With English letters, searching for words like “phone” finds Hindi
        videos too. With Hindi letters, searching by meaning understands them
        much better. Transcripts you already have don’t change: to get one
        again, open it and press Replace.
      </p>
      {error && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {error}
        </p>
      )}
    </section>
  );
}
