import { createApiClient } from "@repo/api-client";

/** The API client for Client Components: same origin through the /api rewrite, so the session
 * cookie goes along by default. */
export const browserApi = createApiClient("/api");
