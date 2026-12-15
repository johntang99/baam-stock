/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Research documents (docs/research/*.md) are bundled as text for /admin/research (one source of truth in the repo).
  experimental: { externalDir: true },
  webpack(config) {
    config.module.rules.push({ test: /\.md$/, type: "asset/source" });
    return config;
  },
};
export default nextConfig;
