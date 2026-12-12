import type { Metadata } from "next";
import { Inter } from "next/font/google";
import { BrandingProvider } from "@/components/BrandingProvider";
import "./globals.css";

const inter = Inter({ subsets: ["latin"], display: "swap", variable: "--font-inter" });

export const metadata: Metadata = {
  title: "GON.PE — Página web, dominio y correo empresarial",
  description:
    "Tu página web y correo empresarial en un solo lugar: usa un dominio .gon.pe incluido, compra uno nuevo o conecta el que ya tienes. Paga en soles.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es" className={inter.variable}>
      <body className="min-h-screen antialiased bg-slate-50 text-slate-900">
        <BrandingProvider>{children}</BrandingProvider>
      </body>
    </html>
  );
}
