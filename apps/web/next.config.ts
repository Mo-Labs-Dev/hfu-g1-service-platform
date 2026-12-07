import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Studio is opened from other PCs in the lab too (e.g. http://10.150.68.160:3000 from the Mac).
  // The dev server (npm run dev) blocks its own scripts for other addresses unless they are listed here -
  // the page then hangs at "Checking login…".
  allowedDevOrigins: [
    "10.150.68.160",
    "10.150.68.*",
    "10.42.0.1",
    "192.168.*.*",
    "*.local",
  ],
};

export default nextConfig;
