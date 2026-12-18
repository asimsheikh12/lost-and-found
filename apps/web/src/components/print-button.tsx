"use client";

export function PrintButton() {
  return (
    <button onClick={() => window.print()} className="rounded-lg border border-input bg-card px-4 py-2 font-medium print:hidden">
      Print
    </button>
  );
}
