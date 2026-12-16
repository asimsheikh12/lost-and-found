// A direct POST can send a file where we expect text; treat that as empty.
export const formText = (value: FormDataEntryValue | null) => (typeof value === "string" ? value.trim() : "");
