"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { motion } from "framer-motion";
import { Reveal } from "@/components/motion/reveal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { REQUEST_DEMO_EVENT, triggerRequestDemo } from "@/lib/request-demo";

export function CTA() {
  const [submitted, setSubmitted] = useState(false);
  const formCardRef = useRef<HTMLDivElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    function handleRequestDemo() {
      formCardRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      window.setTimeout(() => nameInputRef.current?.focus(), 450);
    }
    window.addEventListener(REQUEST_DEMO_EVENT, handleRequestDemo);
    return () => window.removeEventListener(REQUEST_DEMO_EVENT, handleRequestDemo);
  }, []);

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setSubmitted(true);
  };

  return (
    <section className="section-pad relative">
      <div className="radial-glow absolute inset-0 opacity-50" />
      <div className="relative mx-auto max-w-5xl px-6">
        <div className="text-center">
          <Reveal>
            <span className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-4 py-1.5 text-xs uppercase tracking-[0.2em] text-cyan-300">
              Get Started
            </span>
          </Reveal>
          <Reveal delay={0.08}>
            <h2 className="mx-auto mt-6 max-w-3xl text-balance font-heading text-3xl font-semibold leading-tight sm:text-4xl md:text-5xl">
              Transform Neuroimaging Into{" "}
              <span className="gradient-text">Clinical Action.</span>
            </h2>
          </Reveal>
          <Reveal delay={0.16}>
            <p className="mx-auto mt-5 max-w-xl text-balance text-base text-muted-foreground sm:text-lg">
              Stop spending hours writing appeals by hand. See how AuthNeuro turns imaging
              evidence into submission-ready documentation in seconds.
            </p>
          </Reveal>

          <Reveal delay={0.24}>
            <div className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row">
              <Button
                onClick={triggerRequestDemo}
                className="h-12 bg-cyan-400 px-7 text-base font-medium text-[#05070d] hover:bg-cyan-300"
              >
                Request Demo
              </Button>
              <Button
                variant="outline"
                className="h-12 border-white/15 bg-white/[0.03] px-7 text-base hover:bg-white/[0.08]"
              >
                Schedule Consultation
              </Button>
              <Button variant="ghost" className="h-12 px-7 text-base text-muted-foreground hover:text-foreground">
                Explore Research Partnerships
              </Button>
            </div>
          </Reveal>
        </div>

        <Reveal delay={0.3}>
          <div ref={formCardRef} className="glass mx-auto mt-16 max-w-xl rounded-3xl p-8 sm:p-10">
            {submitted ? (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                className="flex flex-col items-center py-6 text-center"
              >
                <span className="flex h-12 w-12 items-center justify-center rounded-full bg-cyan-400/15 text-cyan-300">
                  ✓
                </span>
                <h3 className="mt-4 font-heading text-lg font-semibold text-foreground">
                  Request received
                </h3>
                <p className="mt-2 max-w-sm text-sm text-muted-foreground">
                  A member of our clinical solutions team will reach out shortly to schedule
                  your walkthrough.
                </p>
              </motion.div>
            ) : (
              <form onSubmit={handleSubmit} className="flex flex-col gap-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <Input
                    ref={nameInputRef}
                    required
                    placeholder="Full name"
                    className="h-11 border-white/10 bg-white/[0.02]"
                  />
                  <Input
                    required
                    type="email"
                    placeholder="Work email"
                    className="h-11 border-white/10 bg-white/[0.02]"
                  />
                </div>
                <Input
                  placeholder="Organization"
                  className="h-11 border-white/10 bg-white/[0.02]"
                />
                <Textarea
                  placeholder="Tell us about your documentation workflow"
                  className="min-h-[100px] border-white/10 bg-white/[0.02]"
                />
                <Button
                  type="submit"
                  className="mt-2 h-11 bg-cyan-400 text-sm font-medium text-[#05070d] hover:bg-cyan-300"
                >
                  Submit Request
                </Button>
              </form>
            )}
          </div>
        </Reveal>
      </div>
    </section>
  );
}
