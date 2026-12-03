import type { ReactNode } from "react";

import "./globals.css";

import { Nav } from "@/components/Nav";
import { THEME_SCRIPT } from "@/components/ThemeToggle";
import { getViewer, isFixture } from "@/lib/data";

export const metadata = {
  title: "baam-stock · Research & validation",
  description: "US stock research and forecasts (internal; not investment advice)",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  let viewer = null;
  try {
    viewer = await getViewer();
  } catch {
    viewer = null; // the page itself reports configuration / session problems
  }
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        <Nav viewer={viewer} synthetic={isFixture()} />
        <div className="container">{children}</div>
        <footer className="foot">
          <small>Internal team use only. Not open to the public. Not investment advice. Times are shown in US Eastern Time (ET).</small>
        </footer>
      </body>
    </html>
  );
}
