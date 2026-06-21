"use client";

import { Reveal, SectionHeading } from "@/components/motion/reveal";

const PILLARS = [
  {
    title: "Healthcare Systems",
    description:
      "Built to integrate with existing radiology and EHR workflows across hospital networks and outpatient imaging centers.",
  },
  {
    title: "Neurology Departments",
    description:
      "Designed alongside neurologists and neuroradiologists to reflect real diagnostic and documentation standards.",
  },
  {
    title: "Research Institutions",
    description:
      "Grounded in peer-reviewed morphometric methods and validated against established neuroimaging research.",
  },
  {
    title: "Compliance Frameworks",
    description:
      "Structured around HIPAA-aligned data handling and payer documentation standards from the ground up.",
  },
];

export function Trust() {
  return (
    <section id="trust" className="section-pad relative">
      <div className="mx-auto max-w-6xl px-6">
        <SectionHeading
          eyebrow="Clinical Trust"
          title={
            <>
              Built for{" "}
              <span className="gradient-text">Clinical Confidence.</span>
            </>
          }
          description="Every output is traceable to source imaging data and grounded in established clinical and research standards."
        />

        <div className="mt-16 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {PILLARS.map((pillar, i) => (
            <Reveal key={pillar.title} delay={i * 0.08}>
              <div className="glass h-full rounded-2xl p-6">
                <div className="mb-4 h-px w-10 bg-gradient-to-r from-cyan-400 to-transparent" />
                <h3 className="font-heading text-base font-semibold text-foreground">
                  {pillar.title}
                </h3>
                <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                  {pillar.description}
                </p>
              </div>
            </Reveal>
          ))}
        </div>

        <Reveal delay={0.3}>
          <div className="glass mt-10 flex flex-col items-center justify-between gap-6 rounded-3xl px-8 py-8 text-center sm:flex-row sm:text-left">
            <div>
              <h3 className="font-heading text-lg font-semibold text-foreground">
                Validated Against Published Morphometric Research
              </h3>
              <p className="mt-2 max-w-xl text-sm text-muted-foreground">
                AuthNeuro&apos;s necessity scoring methodology is reviewed by neurology and
                informatics partners and benchmarked against current clinical literature.
              </p>
            </div>
            <span className="font-mono-data shrink-0 rounded-full border border-white/10 px-4 py-2 text-xs uppercase tracking-widest text-cyan-300">
              Research Partnership Program
            </span>
          </div>
        </Reveal>
      </div>
    </section>
  );
}
