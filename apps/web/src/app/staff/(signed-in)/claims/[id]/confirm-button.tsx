"use client";

/** A submit button that asks first: approve, reject and "more proof" can't be undone here. */
export function ConfirmButton({ question, children, className }: { question: string; children: React.ReactNode; className: string }) {
  return (
    <button
      type="submit"
      className={className}
      onClick={(e) => {
        if (!window.confirm(question)) e.preventDefault();
      }}
    >
      {children}
    </button>
  );
}
