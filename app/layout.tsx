import type { Metadata } from "next";
import { Sora } from "next/font/google";
import "./globals.css";

const sora = Sora({ subsets: ["latin"], variable: "--font-sora", display: "swap" });
export const metadata: Metadata = {
  title: "Articog Creative Intelligence",
  description: "Purpose-aware video evaluation and creative quality assurance.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const demoMode = process.env.DEMO_MODE === "true";
  return (
    <html lang="en" className={sora.variable} data-demo-mode={demoMode ? "true" : "false"}>
      <body>
        {demoMode && (
          <aside className="demo-mode-banner" role="status">
            Demo mode: sample data only. Nothing is uploaded, reviewed or saved.
            <span>All content is invented sample data.</span>
          </aside>
        )}
        {children}
      </body>
    </html>
  );
}
