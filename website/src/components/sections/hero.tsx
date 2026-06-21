"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Button } from "@/components/ui/button";
import { triggerRequestDemo } from "@/lib/request-demo";

const NeuralBrainScene = dynamic(
  () => import("@/components/three/neural-brain").then((m) => m.NeuralBrainScene),
  { ssr: false }
);

const HEADLINES = [
  "From Brain Scan to Insurance Appeal in 30 Seconds.",
  "Turn Neuroimaging Into Actionable Clinical Documentation.",
  "Transform Imaging Evidence Into Medical Necessity.",
  "AI That Eliminates Hours of Clinical Paperwork.",
];

export function Hero() {
  const [index, setIndex] = useState(0);

  useEffect(() => {
    const id = setInterval(() => setIndex((i) => (i + 1) % HEADLINES.length), 4200);
    return () => clearInterval(id);
  }, []);

  return (
    <section className="relative flex min-h-screen items-center overflow-hidden pt-32">
      <div className="grid-bg absolute inset-0 opacity-50" />
      <div className="radial-glow absolute inset-0" />
      <div className="absolute inset-0">
        <NeuralBrainScene />
      </div>
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-background/30 via-background/60 to-background" />

      <div className="relative z-10 mx-auto max-w-5xl px-6 text-center">
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6 }}
          className="glass mx-auto mb-6 inline-flex items-center gap-2 rounded-full px-4 py-1.5 text-xs uppercase tracking-[0.2em] text-cyan-300"
        >
          AI-Powered Neuroimaging Documentation Intelligence
        </motion.div>

        <div className="flex min-h-[7.5rem] items-center justify-center sm:min-h-[9.5rem] md:min-h-[12rem]">
          <AnimatePresence mode="wait">
            <motion.h1
              key={index}
              initial={{ opacity: 0, y: 16, filter: "blur(6px)" }}
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={{ opacity: 0, y: -16, filter: "blur(6px)" }}
              transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
              className="text-balance font-heading text-4xl font-semibold leading-[1.05] sm:text-5xl md:text-6xl lg:text-7xl"
            >
              <span className="gradient-text">{HEADLINES[index]}</span>
            </motion.h1>
          </AnimatePresence>
        </div>

        <motion.p
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, delay: 0.15 }}
          className="mx-auto mt-6 max-w-2xl text-base text-muted-foreground sm:text-lg"
        >
          AuthNeuro automatically analyzes structural neuroimaging findings, extracts clinical
          evidence, evaluates medical necessity, and generates insurer-ready documentation —
          turning hours of manual review into seconds of automated intelligence.
        </motion.p>

        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, delay: 0.3 }}
          className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row"
        >
          <Button
            onClick={triggerRequestDemo}
            className="h-12 bg-cyan-400 px-8 text-base font-medium text-[#05070d] hover:bg-cyan-300"
          >
            Request Demo
          </Button>
          <Button
            variant="outline"
            className="h-12 border-white/15 bg-white/[0.03] px-8 text-base hover:bg-white/[0.08]"
          >
            Explore Platform
          </Button>
        </motion.div>
      </div>

      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 1, duration: 0.8 }}
        className="absolute bottom-8 left-1/2 z-10 flex -translate-x-1/2 flex-col items-center gap-2 text-muted-foreground"
      >
        <span className="text-xs uppercase tracking-widest">Scroll</span>
        <div className="flex h-9 w-5 items-start justify-center rounded-full border border-white/15 p-1">
          <motion.div
            animate={{ y: [0, 10, 0] }}
            transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
            className="h-1.5 w-1.5 rounded-full bg-cyan-400"
          />
        </div>
      </motion.div>
    </section>
  );
}
