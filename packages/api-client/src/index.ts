import createClient from "openapi-fetch";
import type { paths } from "./schema";

/** Typed REST client generated from the FastAPI OpenAPI schema. */
export function createApiClient(baseUrl: string) {
  return createClient<paths>({ baseUrl });
}
