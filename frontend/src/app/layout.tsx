import type { Metadata } from "next";
import { AuthProvider } from "@/lib/auth";
import { Navbar } from "@/components/Navbar";
import "./globals.css";

export const metadata: Metadata = {
  title: "CCIP — Clinical Context Intelligence Platform",
  description: "ABDM-Compliant Clinical GraphRAG Synthesizer and Longitudinal Patient Intelligence",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen flex flex-col bg-slate-50">
        <AuthProvider>
          <Navbar />
          <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-6">
            {children}
          </main>
          <footer className="bg-white border-t border-slate-200 py-4 text-center text-xs text-slate-500">
            Clinical Context Intelligence Platform (CCIP) — NHA ABDM M3 Compliant & HIPAA Ready
          </footer>
        </AuthProvider>
      </body>
    </html>
  );
}

