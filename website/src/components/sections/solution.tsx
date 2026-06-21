"use client";

import { useState } from "react";
import { motion } from "framer-motion";
import { Reveal, SectionHeading } from "@/components/motion/reveal";

const STEPS = [
  {
    title: "Read Neuroimaging Outputs",
    description:
      "Ingests FreeSurfer morphometry, structural volumetrics, and radiology reports directly — no manual transcription required.",
  },
  {
    title: "Identify Abnormalities",
    description:
      "Detects cortical thinning, regional atrophy, and structural deviations against normative population baselines.",
  },
  {
    title: "Extract Clinical Evidence",
    description:
      "Surfaces the precise quantitative findings — volume loss percentages, asymmetry indices, z-scores — that support medical necessity.",
  },
  {
    title: "Evaluate Medical Necessity",
    description:
      "Scores findings against configurable insurer criteria and clinical thresholds to determine justification strength.",
  },
  {
    title: "Generate Documentation",
    description:
      "Produces appeal letters, necessity reports, and clinical summaries — formatted and ready for submission.",
  },
];

export function Solution() {
  const [active, setActive] = useState(0);

  return (
    <section id="solution" className="section-pad relative">
      <div className="mx-auto max-w-6xl px-6">
        <SectionHeading
          eyebrow="The Solution"
          title={
            <>
              AuthNeuro Automates{" "}
              <span className="gradient-text">the Entire Workflow.</span>
            </>
          }
          description="One continuous pipeline — from raw imaging output to a submission-ready appeal — replacing days of manual review with seconds of automated intelligence."
        />

        <div className="mt-16 grid gap-10 lg:grid-cols-[0.85fr_1.15fr]">
          <Reveal className="flex flex-col gap-3">
            {STEPS.map((step, i) => (
              <button
                key={step.title}
                onClick={() => setActive(i)}
                className={`group relative w-full rounded-2xl border px-5 py-4 text-left transition-all ${
                  active === i
                    ? "border-cyan-400/40 bg-cyan-400/[0.06]"
                    : "border-white/[0.06] bg-white/[0.01] hover:border-white/[0.12] hover:bg-white/[0.03]"
                }`}
              >
                <div className="flex items-center gap-4">
                  <span
                    className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full font-mono-data text-xs ${
                      active === i
                        ? "bg-cyan-400 text-[#05070d]"
                        : "bg-white/[0.06] text-muted-foreground"
                    }`}
                  >
                    {String(i + 1).padStart(2, "0")}
                  </span>
                  <span
                    className={`font-heading text-base font-semibold ${
                      active === i ? "text-foreground" : "text-muted-foreground"
                    }`}
                  >
                    {step.title}
                  </span>
                </div>
              </button>
            ))}
          </Reveal>

          <Reveal delay={0.1}>
            <motion.div
              key={active}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
              className="glass relative flex h-full min-h-[320px] flex-col justify-between overflow-hidden rounded-3xl p-8"
            >
              <div className="absolute -right-12 -top-12 h-56 w-56 rounded-full bg-cyan-400/10 blur-3xl" />
              <div className="relative">
                <span className="font-mono-data text-xs uppercase tracking-widest text-cyan-300">
                  Step {String(active + 1).padStart(2, "0")} / {String(STEPS.length).padStart(2, "0")}
                </span>
                <h3 className="mt-4 font-heading text-2xl font-semibold sm:text-3xl">
                  {STEPS[active].title}
                </h3>
                <p className="mt-4 max-w-md text-base leading-relaxed text-muted-foreground">
                  {STEPS[active].description}
                </p>
              </div>
              <div className="relative mt-8 flex items-center gap-1.5">
                {STEPS.map((_, i) => (
                  <span
                    key={i}
                    className={`h-1 flex-1 rounded-full transition-colors ${
                      i <= active ? "bg-cyan-400" : "bg-white/[0.08]"
                    }`}
                  />
                ))}
              </div>
            </motion.div>
          </Reveal>
        </div>
      </div>
    </section>
  );
}
