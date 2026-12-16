"use client";

/** A submit button that asks first, for staff actions that can't be undone from the same screen. */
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
