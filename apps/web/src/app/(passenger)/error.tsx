"use client"; // Error boundaries must be Client Components

import { useEffect } from "react";
import { useStrings } from "@/components/language-provider";

// Shown when the API fails or times out. The helplines are written here, not fetched,
// because this page appears exactly when the API can't be reached.
export default function PassengerError({ error, retry }: { error: unknown; retry: () => void }) {
  const t = useStrings();
  useEffect(() => console.error(error), [error]);

  return (
    <div role="alert" className="py-8">
      <h1 className="text-2xl font-semibold">{t.notWorking}</h1>
      <p className="mt-2">{t.callHelpline}</p>
      <ul className="mt-2 list-disc pl-6">
        <li>{t.delhiMetro}: 155370</li>
        <li>{t.northernRailway}: 139</li>
      </ul>
      <button
        type="button"
        onClick={() => retry()}
        className="mt-6 rounded-lg bg-neutral-900 px-5 py-3 text-lg font-medium text-white dark:bg-white dark:text-neutral-900"
      >
        {t.tryAgain}
      </button>
    </div>
  );
}
