"use client";

import { useEffect, useRef } from "react";

/**
 * Brings its place on the page into view. A "#" link can't: the browser
 * looks for its target before a streamed page has loaded it.
 */
export function ScrollHere() {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => ref.current?.scrollIntoView({ block: "center" }), []);
  // Taken out of the layout, so it adds no space of its own.
  return <span ref={ref} className="absolute" />;
}
