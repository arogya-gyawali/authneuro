import { Nav } from "@/components/layout/nav";
import { Footer } from "@/components/layout/footer";
import { Hero } from "@/components/sections/hero";
import { Problem } from "@/components/sections/problem";
import { Solution } from "@/components/sections/solution";
import { Features } from "@/components/sections/features";
import { Technology } from "@/components/sections/technology";
import { Results } from "@/components/sections/results";
import { Trust } from "@/components/sections/trust";
import { Demo } from "@/components/sections/demo";
import { CTA } from "@/components/sections/cta";

export default function Home() {
  return (
    <>
      <Nav />
      <main className="flex-1">
        <Hero />
        <Problem />
        <Solution />
        <Features />
        <Technology />
        <Results />
        <Trust />
        <Demo />
        <CTA />
      </main>
      <Footer />
    </>
  );
}
