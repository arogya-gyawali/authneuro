"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";
import { PlatformMenu } from "@/components/layout/platform-menu";
import { triggerRequestDemo } from "@/lib/request-demo";

const links = [
  { href: "#solution", label: "Platform" },
  { href: "#technology", label: "Technology" },
  { href: "#results", label: "Results" },
  { href: "#trust", label: "Trust" },
];

export function Nav() {
  return (
    <header className="fixed inset-x-0 top-0 z-50">
      <div className="mx-auto max-w-7xl px-4 sm:px-6">
        <div className="glass mt-4 flex items-center justify-between rounded-2xl px-4 py-3 sm:px-5">
          <Link href="/" className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-cyan-400 shadow-[0_0_12px_3px_rgba(34,211,238,0.8)]" />
            <span className="font-heading text-lg font-semibold tracking-tight text-foreground">
              AuthNeuro
            </span>
          </Link>

          <nav className="hidden items-center gap-8 text-sm text-muted-foreground md:flex">
            {links.map((l) => (
              <Link key={l.href} href={l.href} className="transition-colors hover:text-foreground">
                {l.label}
              </Link>
            ))}
          </nav>

          <div className="flex items-center gap-3">
            <PlatformMenu />
            <Button
              onClick={triggerRequestDemo}
              className="h-9 bg-cyan-400 px-4 text-sm font-medium text-[#05070d] hover:bg-cyan-300"
            >
              Request Demo
            </Button>
          </div>
        </div>
      </div>
    </header>
  );
}
