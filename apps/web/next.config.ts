import type { NextConfig } from "next";

// Server-only: where Next.js forwards /api/*. Read at build time, so the default keeps CI builds valid.
const apiInternalUrl = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  transpilePackages: ["@repo/api-client"],
  // The browser sees one domain, so the API's session cookie is a first-party cookie.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiInternalUrl}/:path*` }];
  },
};

export default nextConfig;
