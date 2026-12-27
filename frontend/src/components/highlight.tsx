/** Marks search words in text, without ever treating the text as HTML. */
export function Highlight({ text, terms }: { text: string; terms: string[] }) {
  if (terms.length === 0) return text;

  const pattern = terms
    .map((term) => {
      const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      // The server only matches short words whole, so "ai" isn't in "main".
      return /^[a-z0-9]{1,2}$/.test(term)
        ? `(?<![\\p{L}\\p{N}])${escaped}(?![\\p{L}\\p{N}])`
        : escaped;
    })
    .join("|");

  // Splitting on a capture group puts the matches at odd positions.
  return text.split(new RegExp(`(${pattern})`, "giu")).map((part, index) =>
    index % 2 ? (
      <mark
        key={index}
        className="rounded-xs bg-accent/25 text-inherit [text-decoration:inherit]"
      >
        {part}
      </mark>
    ) : (
      part
    ),
  );
}
