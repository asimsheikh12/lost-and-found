import { en, type Strings } from "./en";
import { hi } from "./hi";

export type Language = "en" | "hi";
export const strings: Record<Language, Strings> = { en, hi };
