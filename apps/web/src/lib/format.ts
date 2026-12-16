export const formatDay = (isoDate: string) =>
  new Date(isoDate).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
