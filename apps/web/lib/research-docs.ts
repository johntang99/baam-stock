// Research documents shown under /admin/research (researcher+). The text is bundled from docs/research at build time.
import aiOutlook from "../../../docs/research/AI_Business_Outlook_2027_ZH.md";
import pdca from "../../../docs/research/PDCA.md";

export type ResearchDoc = { slug: string; title: string; summary: string; updated: string; source: string; path: string };

export const RESEARCH_DOCS: ResearchDoc[] = [
  {
    slug: "ai-outlook-2027",
    title: "2027 年 AI 商业前景与投资分析",
    summary: "AI demand, semiconductors, seven companies, scenarios and a two-year portfolio example, with an independent review (section 15).",
    updated: "2026-12-15",
    source: aiOutlook,
    path: "docs/research/AI_Business_Outlook_2027_ZH.md",
  },
  {
    slug: "pdca",
    title: "Forecast improvement loop (PDCA)",
    summary: "Weekly pre-registered experiments, daily checks, monthly decisions; backlog, graveyard and log (OQ-114).",
    updated: "2026-12-15",
    source: pdca,
    path: "docs/research/PDCA.md",
  },
];

export const researchDoc = (slug: string) => RESEARCH_DOCS.find((d) => d.slug === slug) ?? null;
