"use client";

// Homepage from the Figma design (Part 4). The text box sends what you type
// ("a relaxed Saturday under $80, parks and lunch") to POST /recommendations and
// shows the ranked places right below the form. Arjay's TripList and PlaceList (Part 3) sit below it.

import { useEffect, useRef, useState } from "react";
import { Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import PlaceList from "@/components/PlaceList";
import TripList from "@/components/TripList";
import Recommendations from "@/components/home/Recommendations";
import { getErrorMessage, recommendationsApi } from "@/api/api";
import { setPendingBudget } from "@/lib/activeTrip";
import { planTrip } from "@/lib/planMyDay";
import { useAuth } from "@/context/AuthContext";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { sanitizeText } from "@/lib/validation";

const QUICK_PICKS = [
  { label: "Parks + lunch", text: "Parks and lunch in Balboa Park under $60" },
  { label: "Sunny afternoon", text: "A sunny afternoon at the beach, free" },
  { label: "Date night", text: "Date night with dinner and a sunset view under $100" },
];

const TAGLINE_LINK =
  "rounded underline-offset-4 outline-none hover:text-brand hover:underline focus-visible:underline focus-visible:ring-3 focus-visible:ring-ring/50";

export default function Home() {
  const [prompt, setPrompt] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [planning, setPlanning] = useState(false);
  const [planError, setPlanError] = useState("");
  const { isAuthenticated } = useAuth();
  const router = useRouter();
  const resultsRef = useRef(null);

  useEffect(() => {
    if (result || error) resultsRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [result, error]);

  /** Logged in: build the trip from these results (no new search) and open it in the Route Builder. */
  async function planAndOpen(text, data) {
    setPlanning(true);
    try {
      const trip = await planTrip(text, data);
      router.push(`/plan?trip=${trip.id}`);
    } catch (err) {
      // Nothing was saved; the results stay on the page.
      setPlanError(getErrorMessage(err, "We couldn't plan your day right now. Pick places below, or try again."));
      setPlanning(false);
    }
  }

  function planMyDay(e) {
    e.preventDefault();
    return runPlan(prompt);
  }

  /** A quick pick fills the box and plans the day straight away. */
  function planQuickPick(text) {
    setPrompt(text);
    return runPlan(text);
  }

  async function runPlan(text) {
    const clean = sanitizeText(text, 300);
    if (!clean || loading || planning) return;
    setLoading(true);
    setError("");
    setPlanError("");
    let toPlan = null;
    try {
      const { data } = await recommendationsApi.create(clean);
      setResult(data);
      // The budget you typed becomes the default for the next trip you start.
      setPendingBudget(data.intent?.budget_total > 0 ? data.intent.budget_total : null);
      if (isAuthenticated && data.results.length > 0) toPlan = data;
    } catch (err) {
      setResult(null);
      setError(getErrorMessage(err, "We couldn't get recommendations right now. Please try again."));
    } finally {
      setLoading(false);
    }
    if (toPlan) await planAndOpen(clean, toPlan);
  }

  return (
    <main className="flex flex-1 flex-col">
      <section
        aria-labelledby="hero-title"
        className="relative isolate flex min-h-[calc(100svh-4rem)] flex-col items-center justify-center overflow-hidden px-4 py-16 text-center md:min-h-[44rem]"
      >
        {/* Background photo with a light wash so the dark text stays readable */}
        <div
          aria-hidden="true"
          className="absolute -inset-4 -z-10 bg-cover bg-center"
          style={{ backgroundImage: "url(/images/hero.jpg)" }}
        />
        <div aria-hidden="true" className="absolute inset-0 -z-10 bg-white/60 dark:bg-black/60" />

        <h1
          id="hero-title"
          className="max-w-3xl font-display text-5xl leading-[1.02] font-semibold tracking-tight text-balance text-slate-900 sm:text-6xl lg:text-7xl dark:text-white"
        >
          Plan a day worth leaving home for.
        </h1>
        <p className="mt-5 max-w-xl text-lg text-slate-700 dark:text-slate-200">
          Tell L.A.R.P what you want to do. We&apos;ll help you build the route.
        </p>

        <form
          onSubmit={planMyDay}
          className="mt-10 w-full max-w-3xl rounded-3xl bg-white/95 p-5 text-left shadow-xl ring-1 ring-black/5 sm:p-7 dark:bg-slate-900/95"
        >
          <Label htmlFor="plan-prompt" className="font-heading text-lg font-semibold sm:text-xl">
            What kind of day do you want?
          </Label>
          <Textarea
            id="plan-prompt"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            maxLength={300}
            placeholder="A relaxed Saturday in San Diego under $80. Add parks, coffee, lunch, or anything you love."
            className="mt-3 min-h-24 resize-none border-0 bg-transparent px-0 text-base shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
          <div className="mt-2 flex justify-end">
            <Button type="submit" size="lg" disabled={loading || planning} className="h-11 rounded-full px-6 text-base">
              <Sparkles aria-hidden="true" />
              Plan my day
            </Button>
          </div>
        </form>

        <div className="mt-6 flex flex-wrap justify-center gap-3">
          {QUICK_PICKS.map((pick) => (
            <button
              key={pick.label}
              type="button"
              onClick={() => planQuickPick(pick.text)}
              disabled={loading || planning}
              className="rounded-full bg-brand-soft/90 px-5 py-2 text-sm font-medium text-brand shadow-sm transition-colors outline-none hover:bg-white focus-visible:ring-3 disabled:cursor-wait disabled:opacity-70 focus-visible:ring-ring/50 sm:text-base"
            >
              {pick.label}
            </button>
          ))}
        </div>

        <p className="mt-12 max-w-xs text-[0.7rem] font-medium tracking-[0.2em] text-balance text-slate-700 uppercase sm:max-w-none sm:text-sm sm:tracking-[0.25em] dark:text-slate-300">
          <Link href="/discover" className={TAGLINE_LINK}>
            Find places
          </Link>{" "}
          <span aria-hidden="true">/</span>{" "}
          <Link href="/plan" className={TAGLINE_LINK}>
            Build a route
          </Link>{" "}
          <span aria-hidden="true">/</span>{" "}
          <Link href="/trips" className={TAGLINE_LINK}>
            Keep your spending in view
          </Link>
        </p>
      </section>

      <div ref={resultsRef}>
        <Recommendations result={result} loading={loading} error={error} planning={planning} planError={planError} />
      </div>

      <section className="mx-auto flex w-full max-w-5xl flex-col items-center gap-10 px-4 py-14 sm:px-6">
        <TripList />
        <PlaceList />
      </section>
    </main>
  );
}
