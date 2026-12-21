"use client"; // Error boundaries must be Client Components

import { useEffect } from "react";
import { Banner } from "@/components/banner";

// Shown when the API fails or times out. The helplines are written here, not fetched,
// because this page appears exactly when the API can't be reached.
export default function PassengerError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => console.error(error), [error]);

  return (
    <Banner role="alert">
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Search isn&apos;t working right now</h1>
      <p className="mt-2">Try again in a minute. If it still doesn&apos;t work, call the helpline for your network:</p>
      <ul className="mt-2 list-disc pl-6">
        <li>Delhi Metro: 155370</li>
        <li>Northern Railway: 139</li>
      </ul>
      <button
        type="button"
        onClick={() => retry()}
        className="mt-6 rounded-lg bg-primary px-5 py-3 text-lg font-medium text-primary-foreground"
      >
        Try again
      </button>
    </Banner>
  );
}
