
/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",

  // Required for the local Playwright development server.
  allowedDevOrigins: ["127.0.0.1"],

  // Preserve the existing Tailwind CSS v4 configuration.
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
