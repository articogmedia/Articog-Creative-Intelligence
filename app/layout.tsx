import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

const sora = localFont({
  src: "../public/fonts/Sora[wght].ttf",
  variable: "--font-sora",
  display: "swap",
  weight: "100 800",
});
export const metadata: Metadata = {
  title: "Articog Creative Intelligence",
  description: "Purpose-aware video evaluation and creative quality assurance.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const demoMode = process.env.DEMO_MODE === "true";
  return (
    <html lang="en" className={sora.variable} data-demo-mode={demoMode ? "true" : "false"}>
      <body>{children}</body>
    </html>
  );
}
