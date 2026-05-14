import type { NextConfig } from "next";
import { existsSync } from "node:fs";
import { join } from "node:path";

const cwd = process.cwd();
const frontendFromCwd = join(cwd, "frontend");
const resolvedFrontendRoot = existsSync(join(frontendFromCwd, "package.json"))
  ? frontendFromCwd
  : cwd;

const nextConfig: NextConfig = {
  turbopack: {
    root: resolvedFrontendRoot,
  },
};

export default nextConfig;
