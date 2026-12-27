import Link from "next/link";
import { redirect } from "next/navigation";

export const PAGE_SIZE = 48;

export function readPage(value: string | string[] | undefined) {
  const page = Math.trunc(Number(value));
  return page >= 1 && page <= 10_000 ? page : 1;
}

export function pageQuery(page: number) {
  return `limit=${PAGE_SIZE}&offset=${(page - 1) * PAGE_SIZE}`;
}

export function Pagination({
  path,
  query,
  page,
  total,
}: {
  path: string;
  /** Other URL parameters to keep when changing page. */
  query?: URLSearchParams;
  page: number;
  total: number;
}) {
  const pageLink = (number: number) => {
    const params = new URLSearchParams(query);
    params.set("page", String(number));
    return `${path}?${params}`;
  };
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE));
  // Removing the last video on a page can leave that page empty.
  if (page > lastPage) redirect(pageLink(lastPage));
  if (lastPage === 1) return null;

  return (
    <nav
      aria-label="Pages"
      className="mt-12 flex items-center justify-center gap-5 text-sm"
    >
      {page > 1 && (
        <Link href={pageLink(page - 1)} className="underline">
          Previous
        </Link>
      )}
      <span className="text-muted">
        Page {page} of {lastPage}
      </span>
      {page < lastPage && (
        <Link href={pageLink(page + 1)} className="underline">
          Next
        </Link>
      )}
    </nav>
  );
}
