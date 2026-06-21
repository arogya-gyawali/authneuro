import type { Metadata } from "next";
import { Inter, Plus_Jakarta_Sans, Geist_Mono } from "next/font/google";
import Script from "next/script";
import "./globals.css";
import { SmoothScroll } from "@/components/layout/smooth-scroll";

const SUPPRESS_EXTENSION_ERRORS = `
(function () {
  function isExtensionNoise(value) {
    var text = String(value || "");
    return /chrome-extension:|moz-extension:|MetaMask/i.test(text);
  }
  function shouldSuppress(event) {
    var fromSource = isExtensionNoise(event.filename);
    var fromError = event.error && isExtensionNoise(event.error.stack || event.error.message);
    var fromReason = event.reason && isExtensionNoise(event.reason.stack || event.reason.message);
    return fromSource || fromError || fromReason;
  }
  window.addEventListener("error", function (event) {
    if (shouldSuppress(event)) {
      event.stopImmediatePropagation();
      event.preventDefault();
    }
  }, true);
  window.addEventListener("unhandledrejection", function (event) {
    if (shouldSuppress(event)) {
      event.stopImmediatePropagation();
      event.preventDefault();
    }
  }, true);
})();
`;

const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
});

const jakarta = Plus_Jakarta_Sans({
  variable: "--font-jakarta",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "AuthNeuro — AI-Powered Neuroimaging Documentation Intelligence",
  description:
    "AuthNeuro transforms structural neuroimaging findings into insurer-ready medical necessity reports and insurance appeal documentation in under 30 seconds.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${jakarta.variable} ${geistMono.variable} dark h-full antialiased`}
    >
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <Script
          id="suppress-extension-errors"
          strategy="beforeInteractive"
          dangerouslySetInnerHTML={{ __html: SUPPRESS_EXTENSION_ERRORS }}
        />
        <SmoothScroll>{children}</SmoothScroll>
      </body>
    </html>
  );
}
