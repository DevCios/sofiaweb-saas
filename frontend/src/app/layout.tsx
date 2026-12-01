import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "GON.PE — Subdominios, Hosting WordPress y Correo Empresarial",
  description:
    "Contrata tu subdominio bajo gon.pe, hosting WordPress optimizado y correo empresarial con aprovisionamiento automatizado.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es">
      <body className="min-h-screen antialiased bg-slate-50 text-slate-900">
        {children}
      </body>
    </html>
  );
}
