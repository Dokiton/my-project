import fs from "node:fs";
import path from "node:path";
import type { NextConfig } from "next";

if (!process.env.BACKEND_URL) {
  const rootEnvPath = path.resolve(process.cwd(), "..", ".env");
  if (fs.existsSync(rootEnvPath)) {
    process.loadEnvFile(rootEnvPath);
  }
}

const nextConfig: NextConfig = {
  async rewrites() {
    const backendUrl = process.env.BACKEND_URL?.trim().replace(/\/+$/, "");
    if (!backendUrl) {
      return [];
    }
    return [
      {
        source: "/api/:path*",
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
