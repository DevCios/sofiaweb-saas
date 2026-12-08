import type { Metadata } from "next";
import { BrandingProvider } from "@/components/BrandingProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "GON.PE — Subdominios, Hosting Web y Correo Empresarial",
  description:
    "Contrata tu subdominio bajo gon.pe, elige WordPress o publica tu propio sitio estático y administra tu correo empresarial.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es">
      <body className="min-h-screen antialiased bg-slate-50 text-slate-900">
        <BrandingProvider>{children}</BrandingProvider>
      </body>
    </html>
  );
}
