import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

type Options = Omit<NonNullable<Parameters<typeof createClient>[0]>, "baseUrl">;

/** Typed REST client generated from the FastAPI OpenAPI schema. */
export function createApiClient(baseUrl: string, options: Options = {}) {
  return createClient<paths>({ baseUrl, ...options });
}
