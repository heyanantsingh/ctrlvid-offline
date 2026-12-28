import Link from "next/link";
import { type ReactNode, Suspense } from "react";

import { logout } from "@/app/actions";
import { Credit } from "@/components/credit";
import { ThemeToggle } from "@/components/theme-toggle";

const sections = [
  { name: "Videos", href: "/" },
  { name: "Latest", href: "/latest" },
  { name: "Channels", href: "/channels" },
  { name: "Collections", href: "/collections" },
  { name: "Search", href: "/search" },
  { name: "Ask", href: "/ask" },
] as const;

export function AppShell({
  current,
  children,
}: {
  /** Left out on pages that aren't in the menu. */
  current?: (typeof sections)[number]["name"] | "Settings";
  children: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-7xl px-5 pb-16">
      <header className="flex flex-wrap items-center justify-between gap-y-1 py-5">
        <div className="flex flex-wrap items-center gap-x-6">
          <span className="text-xl font-semibold tracking-tight">CtrlVid</span>
          <nav
            aria-label="Main"
            className="flex flex-wrap gap-x-2 text-sm sm:gap-x-4 sm:text-base"
          >
            {sections.map(({ name, href }) => (
              <Link
                key={name}
                href={href}
                aria-current={name === current ? "page" : undefined}
                className="py-1 text-muted hover:text-ink aria-[current=page]:text-ink aria-[current=page]:underline aria-[current=page]:decoration-accent aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-8"
              >
                {name}
              </Link>
            ))}
          </nav>
        </div>
        <div className="-mx-3 flex items-center">
          <ThemeToggle />
          <Link
            href="/settings"
            aria-current={current === "Settings" ? "page" : undefined}
            className="rounded-md px-3 py-2 text-sm text-muted hover:text-ink aria-[current=page]:text-ink"
          >
            Settings
          </Link>
          <form action={logout}>
            <button className="rounded-md px-3 py-2 text-sm text-muted hover:text-ink">
              Log out
            </button>
          </form>
        </div>
      </header>
      <main>
        <Suspense fallback={<p className="py-10 text-muted">Loading…</p>}>
          {children}
        </Suspense>
      </main>
      <Credit />
    </div>
  );
}
