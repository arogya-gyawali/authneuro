"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";

const STACK = [
  { name: "Anthropic", category: "AI Models", url: "https://www.anthropic.com/" },
  { name: "Redis", category: "Caching & Data Layer", url: "https://redis.io/" },
  { name: "Arize", category: "ML Observability", url: "https://arize.com/" },
  { name: "Deepgram", category: "Speech Recognition", url: "https://deepgram.com/" },
  { name: "Pika", category: "AI Video Generation", url: "https://pika.art/" },
  { name: "Sentry", category: "Error Monitoring", url: "https://sentry.io/welcome/" },
];

export function PlatformMenu() {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  return (
    <div
      ref={containerRef}
      className="relative hidden sm:block"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-expanded={open}
        className="inline-flex h-9 items-center gap-1.5 rounded-lg px-4 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        Explore Platform
        <motion.svg
          animate={{ rotate: open ? 180 : 0 }}
          transition={{ duration: 0.2 }}
          width="10"
          height="10"
          viewBox="0 0 10 10"
          fill="none"
        >
          <path d="M1 3l4 4 4-4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
        </motion.svg>
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: 8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            className="absolute right-0 top-[calc(100%+0.75rem)] w-72 rounded-2xl border border-white/10 bg-[#0a0e18] p-3 shadow-2xl shadow-black/60 backdrop-blur-xl"
          >
            <p className="px-3 pb-2 pt-1 font-mono-data text-[0.65rem] uppercase tracking-widest text-muted-foreground">
              Powered By
            </p>
            <div className="flex flex-col gap-1">
              {STACK.map((tool) => (
                <a
                  key={tool.name}
                  href={tool.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="group flex items-center justify-between rounded-xl px-3 py-2.5 transition-colors hover:bg-white/[0.05]"
                >
                  <span className="text-sm font-medium text-foreground">{tool.name}</span>
                  <span className="text-xs text-muted-foreground transition-colors group-hover:text-cyan-300">
                    {tool.category}
                  </span>
                </a>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
