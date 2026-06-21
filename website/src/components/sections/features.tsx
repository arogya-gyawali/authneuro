"use client";

import { motion } from "framer-motion";
import { Reveal, SectionHeading } from "@/components/motion/reveal";

const FEATURES = [
  {
    title: "Neuroimaging Analysis",
    description:
      "Quantifies cortical thinning, regional atrophy, structural volume loss, and morphometric abnormalities directly from imaging-derived data.",
    tags: ["Cortical Thinning", "Regional Atrophy", "Volume Loss", "Morphometrics"],
  },
  {
    title: "Medical Necessity Engine",
    description:
      "Maps quantitative findings to clinical thresholds and insurer-specific criteria, scoring the strength of medical justification.",
    tags: ["Clinical Thresholds", "Insurer Criteria", "Justification Score"],
  },
  {
    title: "AI Appeal Generation",
    description:
      "Drafts complete appeal letters, necessity reports, clinical summaries, and justification briefs in clinical-grade language.",
    tags: ["Appeal Letters", "Necessity Reports", "Justification Briefs"],
  },
  {
    title: "Clinical Dashboard",
    description:
      "Visualizes brain structures, risk indicators, and documentation status in a single precision-focused operational view.",
    tags: ["Brain Structures", "Risk Indicators", "Live Metrics"],
  },
  {
    title: "Rapid Documentation",
    description:
      "Compresses what once took hours of cross-referencing and drafting into a single automated pass measured in seconds.",
    tags: ["Hours → Seconds", "Automated Drafting", "Submission-Ready"],
  },
];

export function Features() {
  return (
    <section className="section-pad relative">
      <div className="grid-bg absolute inset-0 opacity-[0.15]" />
      <div className="relative mx-auto max-w-6xl px-6">
        <SectionHeading
          eyebrow="Platform Features"
          title={
            <>
              Every Layer of the Workflow,{" "}
              <span className="gradient-text">Automated.</span>
            </>
          }
        />

        <div className="mt-16 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((feature, i) => (
            <Reveal key={feature.title} delay={(i % 3) * 0.08}>
              <motion.div
                whileHover={{ y: -6 }}
                transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
                className="glass group relative flex h-full flex-col overflow-hidden rounded-3xl p-7"
              >
                <div className="absolute inset-0 opacity-0 transition-opacity duration-500 group-hover:opacity-100">
                  <div className="absolute -right-16 -top-16 h-48 w-48 rounded-full bg-cyan-400/15 blur-3xl" />
                </div>
                <div className="relative">
                  <div className="mb-5 flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400/20 to-blue-500/20">
                    <span className="font-mono-data text-sm text-cyan-300">
                      {String(i + 1).padStart(2, "0")}
                    </span>
                  </div>
                  <h3 className="font-heading text-lg font-semibold text-foreground">
                    {feature.title}
                  </h3>
                  <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                    {feature.description}
                  </p>
                  <div className="mt-5 flex flex-wrap gap-2">
                    {feature.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded-full border border-white/[0.08] bg-white/[0.02] px-2.5 py-1 text-[0.7rem] text-muted-foreground"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>
              </motion.div>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
