"use client";

import { Reveal, SectionHeading } from "@/components/motion/reveal";
import { Counter } from "@/components/motion/counter";

const METRICS = [
  { value: 90, suffix: "%", label: "Reduction in Documentation Time" },
  { value: 30, suffix: "s", label: "To Generate a Full Appeal Package" },
  { value: 4, suffix: " hrs", label: "Saved Per Case, on Average" },
  { value: 3, suffix: "x", label: "Faster Authorization Workflows" },
];

export function Results() {
  return (
    <section id="results" className="section-pad relative">
      <div className="radial-glow absolute inset-0 opacity-60" />
      <div className="relative mx-auto max-w-6xl px-6">
        <SectionHeading
          eyebrow="Results"
          title={
            <>
              Measurable Impact for{" "}
              <span className="gradient-text">Healthcare Teams.</span>
            </>
          }
          description="AuthNeuro doesn't just speed up paperwork — it changes how quickly patients receive approved care."
        />

        <div className="mt-16 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {METRICS.map((metric, i) => (
            <Reveal key={metric.label} delay={i * 0.1}>
              <div className="glass relative flex h-full flex-col items-center justify-center overflow-hidden rounded-3xl px-6 py-10 text-center">
                <div className="absolute -bottom-10 left-1/2 h-32 w-32 -translate-x-1/2 rounded-full bg-blue-500/15 blur-3xl" />
                <div className="relative font-heading text-4xl font-semibold text-foreground sm:text-5xl">
                  <span className="gradient-text">
                    <Counter value={metric.value} suffix={metric.suffix} />
                  </span>
                </div>
                <p className="relative mt-4 text-sm text-muted-foreground">{metric.label}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
