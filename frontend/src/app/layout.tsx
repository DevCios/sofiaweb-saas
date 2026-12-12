import type { Metadata } from "next";
import { Schibsted_Grotesk } from "next/font/google";
import { BrandingProvider } from "@/components/BrandingProvider";
import "./globals.css";

const schibsted = Schibsted_Grotesk({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-schibsted",
});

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
    <html lang="es" className={schibsted.variable}>
      <body className="min-h-screen antialiased bg-mist text-ink">
        <BrandingProvider>{children}</BrandingProvider>
      </body>
    </html>
  );
}
