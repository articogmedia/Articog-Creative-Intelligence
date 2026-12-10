import type { Metadata } from "next"; import { Sora } from "next/font/google"; import "./globals.css";
const sora=Sora({subsets:["latin"],variable:"--font-sora",display:"swap"});
export const metadata:Metadata={title:"Articog Creative Intelligence",description:"Purpose-aware video evaluation and creative quality assurance."};
export default function RootLayout({children}:{children:React.ReactNode}){return <html lang="en" className={sora.variable}><body>{children}</body></html>}