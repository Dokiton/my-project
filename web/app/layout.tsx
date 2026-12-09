import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Educational AI Platform",
  description: "Жергілікті ЖИ негізіндегі білім беру платформасы",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="kk" suppressHydrationWarning>
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        {children}
      </body>
    </html>
  );
}
