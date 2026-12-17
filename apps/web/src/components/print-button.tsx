"use client";

export function PrintButton() {
  return (
    <button onClick={() => window.print()} className="rounded-lg border border-neutral-500 px-4 py-2 font-medium print:hidden">
      Print
    </button>
  );
}
