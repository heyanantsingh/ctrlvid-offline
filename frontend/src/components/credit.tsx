import Link from "next/link";

/** Where people find the code, and can ask questions. */
export const SOURCE = "https://github.com/heyanantsingh/ctrlvid-offline";

/** Says whose videos these are, below every page. */
export const Credit = () => (
  <footer className="mt-24 border-t border-line pt-5 text-sm text-muted">
    <p>
      Videos, pictures and details come from{" "}
      <Out href="https://www.youtube.com">YouTube</Out>. CtrlVid is
      independent, and isn’t made or endorsed by YouTube or Google.
    </p>
    <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
      <Link href="/privacy" className="underline">
        Privacy and terms
      </Link>
      <Out href="https://www.youtube.com/t/terms">YouTube’s terms</Out>
      <Out href={SOURCE}>Code</Out>
    </p>
  </footer>
);

export const Out = ({ href, children }: { href: string; children: string }) => (
  <a href={href} target="_blank" rel="noreferrer" className="underline">
    {children}
  </a>
);
