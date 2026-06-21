"use client";

import { motion } from "framer-motion";
import { Reveal, SectionHeading } from "@/components/motion/reveal";

const WORKFLOW = [
  {
    label: "Upload",
    title: "FreeSurfer, CSV, JSON & Morphometry",
    description:
      "Drop in structural outputs directly from your neuroimaging pipeline — no reformatting, no manual entry.",
  },
  {
    label: "Extract",
    title: "AI Extraction Engine",
    description:
      "Identifies degeneration patterns, volume loss, and structural abnormalities across every brain region in the dataset.",
  },
  {
    label: "Evaluate",
    title: "Medical Necessity Analysis",
    description:
      "Benchmarks extracted findings against configurable insurer criteria to quantify justification strength.",
  },
  {
    label: "Generate",
    title: "Documentation Generation",
    description:
      "Produces appeal letters, clinical reports, and justification packages — formatted for immediate submission.",
  },
];

export function Technology() {
  return (
    <section id="technology" className="section-pad relative">
      <div className="mx-auto max-w-6xl px-6">
        <SectionHeading
          eyebrow="Technology"
          title={
            <>
              Built on Advanced{" "}
              <span className="gradient-text">Neuroimaging Intelligence.</span>
            </>
          }
          description="A single pipeline carries structural data from raw upload to submission-ready documentation — fully traceable at every stage."
        />

        <div className="relative mt-20">
          <div className="absolute left-0 right-0 top-6 hidden h-px bg-gradient-to-r from-transparent via-white/10 to-transparent lg:block" />
          <div className="grid gap-8 lg:grid-cols-4">
            {WORKFLOW.map((step, i) => (
              <Reveal key={step.label} delay={i * 0.12}>
                <div className="relative flex flex-col">
                  <div className="relative mb-6 flex items-center gap-3">
                    <motion.div
                      initial={{ scale: 0.6, opacity: 0 }}
                      whileInView={{ scale: 1, opacity: 1 }}
                      viewport={{ once: true }}
                      transition={{ duration: 0.5, delay: i * 0.12 }}
                      className="relative flex h-12 w-12 shrink-0 items-center justify-center rounded-full border border-cyan-400/30 bg-cyan-400/[0.08]"
                    >
                      <span className="font-mono-data text-sm text-cyan-300">
                        {String(i + 1).padStart(2, "0")}
                      </span>
                      <motion.span
                        className="absolute inset-0 rounded-full border border-cyan-400/40"
                        animate={{ scale: [1, 1.4], opacity: [0.5, 0] }}
                        transition={{ duration: 2, repeat: Infinity, delay: i * 0.4 }}
                      />
                    </motion.div>
                    <span className="font-mono-data text-xs uppercase tracking-widest text-muted-foreground">
                      {step.label}
                    </span>
                  </div>
                  <div className="glass flex-1 rounded-2xl p-6">
                    <h3 className="font-heading text-lg font-semibold text-foreground">
                      {step.title}
                    </h3>
                    <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                      {step.description}
                    </p>
                  </div>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
