"use client";

import { useEffect, useState } from "react";

type Mode = "system" | "light" | "dark";
const NEXT: Record<Mode, Mode> = { system: "light", light: "dark", dark: "system" };
const TEXT: Record<Mode, string> = { system: "Theme: auto", light: "Theme: light", dark: "Theme: dark" };

// Sets <html data-theme>; "system" removes it so prefers-color-scheme decides (globals.css). Stored per browser.
export function ThemeToggle() {
  const [mode, setMode] = useState<Mode>("system");
  useEffect(() => {
    const m = localStorage.getItem("theme");
    if (m === "light" || m === "dark") setMode(m);
  }, []);
  const next = () => {
    const m = NEXT[mode];
    setMode(m);
    if (m === "system") {
      localStorage.removeItem("theme");
      document.documentElement.removeAttribute("data-theme");
    } else {
      localStorage.setItem("theme", m);
      document.documentElement.setAttribute("data-theme", m);
    }
  };
  return (
    <button type="button" className="theme-toggle" onClick={next} data-testid="theme-toggle" aria-label={`${TEXT[mode]} (click to change)`}>
      {mode === "dark" ? "☾" : mode === "light" ? "☀" : "◐"}
    </button>
  );
}

// Runs before paint so a stored choice does not flash the other theme.
export const THEME_SCRIPT = `try{var t=localStorage.getItem("theme");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}`;
