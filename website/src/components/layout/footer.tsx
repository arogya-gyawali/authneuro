import Link from "next/link";

const COLUMNS = [
  {
    heading: "Platform",
    links: ["Neuroimaging Analysis", "Medical Necessity Engine", "AI Appeal Generation", "Clinical Dashboard"],
  },
  {
    heading: "Company",
    links: ["About", "Research Partnerships", "Careers", "Contact"],
  },
  {
    heading: "Resources",
    links: ["Documentation", "Compliance", "Validation Studies", "Security"],
  },
];

export function Footer() {
  return (
    <footer className="relative border-t border-white/[0.06]">
      <div className="mx-auto max-w-6xl px-6 py-16">
        <div className="grid gap-12 sm:grid-cols-2 lg:grid-cols-4">
          <div className="lg:col-span-1">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-cyan-400 shadow-[0_0_12px_3px_rgba(34,211,238,0.8)]" />
              <span className="font-heading text-lg font-semibold text-foreground">AuthNeuro</span>
            </div>
            <p className="mt-4 max-w-xs text-sm text-muted-foreground">
              AI-powered neuroimaging documentation intelligence for modern clinical teams.
            </p>
          </div>

          {COLUMNS.map((col) => (
            <div key={col.heading}>
              <h4 className="font-mono-data text-xs uppercase tracking-widest text-muted-foreground">
                {col.heading}
              </h4>
              <ul className="mt-4 flex flex-col gap-3">
                {col.links.map((link) => (
                  <li key={link}>
                    <Link
                      href="#"
                      className="text-sm text-muted-foreground transition-colors hover:text-foreground"
                    >
                      {link}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        <div className="mt-16 flex flex-col items-center justify-between gap-4 border-t border-white/[0.06] pt-8 text-xs text-muted-foreground sm:flex-row">
          <span>&copy; {new Date().getFullYear()} AuthNeuro. All rights reserved.</span>
          <div className="flex items-center gap-6">
            <Link href="#" className="hover:text-foreground">Privacy Policy</Link>
            <Link href="#" className="hover:text-foreground">Terms of Service</Link>
          </div>
        </div>
      </div>
    </footer>
  );
}
