"use client";

import { Reveal, SectionHeading } from "@/components/motion/reveal";
import { Counter } from "@/components/motion/counter";
import { motion } from "framer-motion";

const STATS = [
  { value: 3, suffix: "+ hrs", label: "Spent per insurance appeal, per case" },
  { value: 48, suffix: "%", label: "Of prior authorizations face initial denial" },
  { value: 12, suffix: "M+", label: "Denied authorizations across the U.S. annually" },
  { value: 6, suffix: " wks", label: "Average delay before treatment is approved" },
];

const BOTTLENECKS = [
  {
    title: "Prior Authorization Delays",
    description:
      "Insurers require detailed clinical justification before approving advanced imaging-based treatment — and most documentation is built manually.",
  },
  {
    title: "Manual Appeal Writing",
    description:
      "Denied claims require physicians to draft narrative appeals by hand, cross-referencing imaging reports against payer criteria line by line.",
  },
  {
    title: "Documentation Bottlenecks",
    description:
      "Radiology findings, morphometric data, and clinical notes live in disconnected systems, forcing slow, error-prone manual synthesis.",
  },
  {
    title: "Physician Overload",
    description:
      "Neurologists lose hours each week to paperwork instead of patient care, compounding burnout across already-strained departments.",
  },
  {
    title: "Delayed Treatment",
    description:
      "Every hour spent on documentation is an hour patients wait for care — administrative friction directly extends time-to-treatment.",
  },
];

export function Problem() {
  return (
    <section className="section-pad relative">
      <div className="mx-auto max-w-6xl px-6">
        <SectionHeading
          eyebrow="The Administrative Burden"
          title={
            <>
              Clinicians Spend Hours Translating{" "}
              <span className="gradient-text">Evidence Into Documentation.</span>
            </>
          }
          description="Every denied authorization sends clinical teams back to square one — manually re-reading imaging, re-justifying necessity, and re-writing appeals from scratch."
        />

        <div className="mt-16 grid grid-cols-2 gap-4 sm:grid-cols-4">
          {STATS.map((stat, i) => (
            <Reveal key={stat.label} delay={i * 0.08}>
              <div className="glass flex h-full flex-col items-center justify-center rounded-2xl px-4 py-8 text-center">
                <div className="font-heading text-3xl font-semibold text-cyan-300 sm:text-4xl">
                  <Counter value={stat.value} suffix={stat.suffix} />
                </div>
                <p className="mt-3 text-xs text-muted-foreground sm:text-sm">{stat.label}</p>
              </div>
            </Reveal>
          ))}
        </div>

        <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {BOTTLENECKS.map((item, i) => (
            <Reveal key={item.title} delay={i * 0.06} className="lg:col-span-1 sm:col-span-1">
              <motion.div
                whileHover={{ y: -4 }}
                transition={{ duration: 0.3 }}
                className="glass relative h-full overflow-hidden rounded-2xl p-6"
              >
                <div className="mb-4 h-px w-10 bg-gradient-to-r from-cyan-400 to-transparent" />
                <h3 className="font-heading text-base font-semibold text-foreground">
                  {item.title}
                </h3>
                <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                  {item.description}
                </p>
              </motion.div>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
