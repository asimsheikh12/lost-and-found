"use client";

import { useId, useRef } from "react";

import { Button } from "@/components/ui/button";

type Props = {
  /** Up to the first "?" is the dialog's title. The rest goes under it. */
  question: string;
  children: React.ReactNode;
  className: string;
  /** Red, for something that gets deleted, closed or refused. */
  danger?: boolean;
};

/** A submit button that asks first, for actions that can't be undone from the same screen. */
export function ConfirmButton({ question, children, className, danger = false }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  const [title, ...rest] = question.split(/(?<=\?) /);
  const details = rest.join(" ");
  return (
    <>
      {/* The form's first submit button, so Enter in a text field asks too. */}
      <button
        type="submit"
        aria-haspopup="dialog"
        className={className}
        onClick={(e) => {
          e.preventDefault();
          if (e.currentTarget.form?.reportValidity()) dialog.current?.showModal();
        }}
      >
        {children}
      </button>
      <dialog
        ref={dialog}
        role="alertdialog"
        aria-labelledby={`${id}title`}
        aria-describedby={details ? `${id}details` : undefined}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-3xl border bg-card p-6 text-left text-base font-normal text-foreground shadow-xl backdrop:bg-foreground/40 backdrop:backdrop-blur-xs open:animate-in open:fade-in-0 open:zoom-in-95 motion-reduce:animate-none"
      >
        <h2 id={`${id}title`} className="text-xl font-semibold wrap-anywhere">
          {title}
        </h2>
        {details && (
          <p id={`${id}details`} className="mt-2 text-muted-foreground">
            {details}
          </p>
        )}
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="outline" className="h-11 px-5 text-base" onClick={() => dialog.current?.close()}>
            Go back
          </Button>
          <Button
            type="submit"
            className={`h-11 px-5 text-base ${danger ? "bg-red-700 hover:bg-red-800" : ""}`}
            onClick={() => dialog.current?.close()}
          >
            {children}
          </Button>
        </div>
      </dialog>
    </>
  );
}
