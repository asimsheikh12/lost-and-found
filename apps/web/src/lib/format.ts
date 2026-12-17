export const formatDay = (isoDate: string, locale = "en-IN") =>
  new Date(isoDate).toLocaleDateString(locale, { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });

export const formatTime = (isoDate: string, locale: string) =>
  new Date(isoDate).toLocaleString(locale, {
    day: "numeric",
    month: "long",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  });

/** Today whatever the server's clock, as YYYY-MM-DD for a date input. */
export const todayInIndia = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

export function formatWait(totalMinutes: number) {
  const h = Math.floor(totalMinutes / 60);
  const m = totalMinutes % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}
