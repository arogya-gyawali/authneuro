"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Reveal, SectionHeading } from "@/components/motion/reveal";
import { Button } from "@/components/ui/button";

type StageId = "idle" | "ingest" | "extract" | "evaluate" | "generate" | "complete";

const STAGES: { id: StageId; label: string; log: string }[] = [
  { id: "ingest", label: "Ingesting Data", log: "Parsing hippocampal_aseg_volumes.csv ..." },
  { id: "extract", label: "Extracting Evidence", log: "Detected 18.4% left hippocampal volume loss" },
  { id: "evaluate", label: "Evaluating Necessity", log: "Scoring against payer criteria set: Medicare LCD L34538" },
  { id: "generate", label: "Generating Documentation", log: "Drafting medical necessity appeal letter ..." },
  { id: "complete", label: "Complete", log: "Appeal package ready for review" },
];

const RESULT_METRICS = [
  { label: "Hippocampal Volume Loss", value: "18.4%", tone: "text-amber-300" },
  { label: "Asymmetry Index", value: "0.27", tone: "text-cyan-300" },
  { label: "Medical Necessity Score", value: "92 / 100", tone: "text-emerald-300" },
  { label: "Documentation Time", value: "27s", tone: "text-cyan-300" },
];

export function Demo() {
  const [stageIndex, setStageIndex] = useState(-1);
  const [running, setRunning] = useState(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const run = () => {
    if (running) return;
    setRunning(true);
    setStageIndex(0);
  };

  useEffect(() => {
    if (!running) return;
    if (stageIndex < 0 || stageIndex >= STAGES.length - 1) return;
    timeoutRef.current = setTimeout(() => setStageIndex((i) => i + 1), 1100);
    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
    };
  }, [running, stageIndex]);

  useEffect(() => {
    if (stageIndex === STAGES.length - 1) {
      const t = setTimeout(() => setRunning(false), 200);
      return () => clearTimeout(t);
    }
  }, [stageIndex]);

  const reset = () => {
    setStageIndex(-1);
    setRunning(false);
  };

  const isComplete = stageIndex === STAGES.length - 1;

  return (
    <section className="section-pad relative">
      <div className="mx-auto max-w-5xl px-6">
        <SectionHeading
          eyebrow="Interactive Demo"
          title={
            <>
              See the Pipeline{" "}
              <span className="gradient-text">Run in Real Time.</span>
            </>
          }
          description="A simulated walkthrough of the same pipeline that powers AuthNeuro — from raw imaging data to a completed appeal package."
        />

        <Reveal delay={0.1}>
          <div className="glass relative mt-14 overflow-hidden rounded-3xl p-6 sm:p-10">
            <div className="flex flex-col items-center justify-between gap-4 sm:flex-row">
              <div className="flex items-center gap-3">
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
                <span className="font-mono-data text-sm text-muted-foreground">
                  hippocampal_aseg_volumes.csv
                </span>
              </div>
              {!running && !isComplete ? (
                <Button
                  onClick={run}
                  className="h-10 bg-cyan-400 px-6 text-sm font-medium text-[#05070d] hover:bg-cyan-300"
                >
                  Run Simulation
                </Button>
              ) : (
                <Button
                  onClick={reset}
                  variant="outline"
                  disabled={running && !isComplete}
                  className="h-10 border-white/15 bg-white/[0.03] px-6 text-sm hover:bg-white/[0.08]"
                >
                  {isComplete ? "Reset" : "Running…"}
                </Button>
              )}
            </div>

            <div className="mt-8 flex items-center gap-1.5">
              {STAGES.map((stage, i) => (
                <div key={stage.id} className="flex flex-1 items-center gap-1.5">
                  <span
                    className={`h-1 flex-1 rounded-full transition-colors duration-500 ${
                      i <= stageIndex ? "bg-cyan-400" : "bg-white/[0.08]"
                    }`}
                  />
                </div>
              ))}
            </div>

            <div className="mt-8 grid gap-8 lg:grid-cols-2">
              <div className="font-mono-data min-h-[180px] rounded-2xl border border-white/[0.06] bg-black/30 p-5 text-sm">
                <AnimatePresence>
                  {stageIndex < 0 ? (
                    <motion.p
                      key="placeholder"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      className="text-muted-foreground"
                    >
                      Awaiting input — press &quot;Run Simulation&quot; to begin.
                    </motion.p>
                  ) : (
                    STAGES.slice(0, stageIndex + 1).map((stage) => (
                      <motion.div
                        key={stage.id}
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.4 }}
                        className="mb-2 flex items-start gap-2"
                      >
                        <span className="text-cyan-400">›</span>
                        <span className="text-muted-foreground">{stage.log}</span>
                      </motion.div>
                    ))
                  )}
                </AnimatePresence>
              </div>

              <div className="grid grid-cols-2 gap-3">
                {RESULT_METRICS.map((metric, i) => (
                  <motion.div
                    key={metric.label}
                    initial={{ opacity: 0, scale: 0.92 }}
                    animate={
                      isComplete
                        ? { opacity: 1, scale: 1 }
                        : { opacity: 0.3, scale: 0.96 }
                    }
                    transition={{ duration: 0.4, delay: isComplete ? i * 0.08 : 0 }}
                    className="rounded-2xl border border-white/[0.06] bg-white/[0.02] p-4"
                  >
                    <p className="text-xs text-muted-foreground">{metric.label}</p>
                    <p className={`mt-2 font-heading text-xl font-semibold ${metric.tone}`}>
                      {metric.value}
                    </p>
                  </motion.div>
                ))}
              </div>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  );
}
