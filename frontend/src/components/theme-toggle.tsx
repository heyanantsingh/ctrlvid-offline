"use client";

export function ThemeToggle() {
  function toggle() {
    const root = document.documentElement;
    const next = root.dataset.theme === "light" ? "dark" : "light";
    root.dataset.theme = next;
    try {
      localStorage.theme = next;
    } catch {
      // Storage can be blocked; the theme still applies to this page.
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      className="rounded-md px-3 py-2 text-sm text-muted hover:text-ink"
    >
      Switch theme
    </button>
  );
}
