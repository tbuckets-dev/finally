import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

// Production: a static export (frontend/out/) served by FastAPI from the same
// origin, so the app only ever calls relative /api/... URLs.
// Development (`next dev`): no export, and /api/* is proxied to the backend.
const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";

export default function config(phase: string): NextConfig {
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    return {
      async rewrites() {
        return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
      },
    };
  }
  return {
    output: "export",
    images: { unoptimized: true },
  };
}
