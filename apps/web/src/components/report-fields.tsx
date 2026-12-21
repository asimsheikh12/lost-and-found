import type { Ref } from "react";
import { input } from "./sign-in-fields";

export type LossFields = { text: string; lost_on: string; lost_location: string };

/** What, when and where. The passenger's form and the one staff fill in for a walk-in share it. */
export function ReportFields({ fields, today, textRef }: { fields: LossFields; today: string; textRef?: Ref<HTMLTextAreaElement> }) {
  return (
    <>
      <label className="block font-medium">
        What did you lose?
        <textarea
          ref={textRef}
          name="text"
          required
          minLength={10}
          maxLength={1000}
          rows={5}
          defaultValue={fields.text}
          aria-describedby="text-hint"
          className={input}
        />
      </label>
      <p id="text-hint" className="text-sm text-muted-foreground">
        Colour, brand, what was inside, any marks or stickers.
      </p>
      <label className="block font-medium">
        When did you lose it?
        <input name="lost_on" type="date" required max={today} defaultValue={fields.lost_on} aria-describedby="date-hint" className={input} />
      </label>
      <p id="date-hint" className="text-sm text-muted-foreground">
        Not sure? Pick the earliest day it could have been.
      </p>
      <label className="block font-medium">
        Station, line or train (optional)
        <input name="lost_location" maxLength={200} defaultValue={fields.lost_location} className={input} />
      </label>
    </>
  );
}

/** Which network it was lost on. */
export function NetworkField({ networks, chosen }: { networks: [string, string][]; chosen: string }) {
  return (
    <label className="block font-medium">
      Where did you lose it?
      {/* The key remounts the list: React's form reset would put it back on the first option. */}
      <select key={chosen} name="transit_operator_id" required defaultValue={chosen} className={input}>
        <option value="" disabled>
          Choose a network
        </option>
        {networks.map(([id, name]) => (
          <option key={id} value={id}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}
