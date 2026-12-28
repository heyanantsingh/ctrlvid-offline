const compact = new Intl.NumberFormat("en", { notation: "compact" });
const date = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeZone: "UTC",
});

export function formatDuration(totalSeconds: number) {
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = String(totalSeconds % 60).padStart(2, "0");
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}`
    : `${minutes}:${seconds}`;
}

/** A video's page on YouTube, starting at a moment if one is given. */
export const watchUrl = (youtubeId: string, seconds?: number | null) =>
  `https://www.youtube.com/watch?v=${youtubeId}${seconds ? `&t=${seconds}s` : ""}`;

export const formatCount = (count: number) => compact.format(count);

export const formatViews = (views: number) =>
  `${compact.format(views)} ${views === 1 ? "view" : "views"}`;

export const formatDate = (iso: string) => date.format(new Date(iso));

const localTime = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "short",
});

/** In the server's time zone, which is yours while CtrlVid runs locally. */
export const formatTime = (iso: string) => localTime.format(new Date(iso));

export const plural = (count: number, noun: string) =>
  `${count.toLocaleString("en")} ${noun}${count === 1 ? "" : "s"}`;
