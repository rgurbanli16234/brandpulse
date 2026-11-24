import { Link } from "@tanstack/react-router";
import { ArrowLeft } from "lucide-react";
import { useTranslation } from "react-i18next";

import { SiteFooter } from "@/components/site/SiteFooter";
import { SiteNav } from "@/components/site/SiteNav";

export type LegalDoc = "privacy" | "terms";

/** Full base keys so the typed `t()` call sees literal translation keys. */
const PRIVACY_SECTIONS = [
  "legal:privacy.sections.collect",
  "legal:privacy.sections.use",
  "legal:privacy.sections.storage",
  "legal:privacy.sections.sharing",
  "legal:privacy.sections.rights",
  "legal:privacy.sections.contact",
] as const;

const TERMS_SECTIONS = [
  "legal:terms.sections.service",
  "legal:terms.sections.accounts",
  "legal:terms.sections.use",
  "legal:terms.sections.data",
  "legal:terms.sections.availability",
  "legal:terms.sections.liability",
] as const;

/** Shared layout for the Privacy Policy and Terms pages (content lives in the `legal` namespace). */
export function LegalPage({ doc }: { doc: LegalDoc }) {
  const { t } = useTranslation(["legal", "common"]);
  const titleKey = doc === "privacy" ? "legal:privacy.title" : "legal:terms.title";
  const introKey = doc === "privacy" ? "legal:privacy.intro" : "legal:terms.intro";
  const sections = doc === "privacy" ? PRIVACY_SECTIONS : TERMS_SECTIONS;

  return (
    <div className="min-h-screen bg-background text-foreground">
      <SiteNav />
      <main className="mx-auto max-w-3xl px-6 pb-24 pt-32 md:px-10">
        <Link
          to="/"
          className="inline-flex items-center gap-2 text-sm font-semibold text-muted-foreground transition-colors hover:text-primary"
        >
          <ArrowLeft className="h-4 w-4" />
          {t("legal:backHome")}
        </Link>

        <h1 className="mt-8 text-4xl font-serif leading-tight md:text-5xl">{t(titleKey)}</h1>
        <p className="mt-3 text-xs font-bold uppercase tracking-widest text-muted-foreground">
          {t("legal:lastUpdated")}
        </p>

        <div className="mt-6 rounded-2xl border border-risk-high/30 bg-risk-high/10 p-4 text-sm font-semibold leading-relaxed text-risk-high">
          {t("legal:draftNotice")}
        </div>

        <p className="mt-8 text-lg leading-relaxed text-muted-foreground">{t(introKey)}</p>

        <div className="mt-10 space-y-8">
          {sections.map((base) => (
            <section key={base}>
              <h2 className="text-xl font-serif md:text-2xl">{t(`${base}.title`)}</h2>
              <p className="mt-3 leading-relaxed text-muted-foreground">{t(`${base}.body`)}</p>
            </section>
          ))}
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
