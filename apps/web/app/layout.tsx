import type { Metadata } from "next";
import "./globals.css";
import LanguageRuntime from "@/components/common/LanguageRuntime";

export const metadata: Metadata = {
  title: "Robo Studio",
  description: "HFU robot engineering platform - G1, A1 and more",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="m-0 bg-white">
        {children}
        <LanguageRuntime />
      </body>
    </html>
  );
}