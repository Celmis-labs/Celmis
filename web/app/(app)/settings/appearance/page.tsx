"use client";

import { PageHeader, PageShell } from "@/components/page-shell";
import { LanguageSelect } from "@/components/language-switcher";
import { ThemeChoiceControl } from "@/components/theme-toggle";
import { useUiVersion } from "@/components/ui-version";
import { FormSection, FormSections } from "@/components/ui/form-section";
import { Label } from "@/components/ui/label";
import { LOCALES, useT } from "@/lib/i18n";
import { SavedFlag, useSavedFlag } from "../_components/saved-flag";

/**
 * Settings > Personal > Appearance and language. Theme and language, which
 * lived as two small controls in the sidebar footer. Both apply at once and
 * save themselves: the theme in localStorage (`theme`, none = the system),
 * the language in the `locale` cookie. The sidebar keeps its own copies.
 */
export default function AppearancePage() {
  const t = useT();
  const { v2 } = useUiVersion();
  const theme = useSavedFlag();
  const language = useSavedFlag();
  return (
    <PageShell>
      <PageHeader
        variant="current"
        title={t("settings.appearance.title")}
        description={t("settings.appearance.subtitle")}
        // The classic navigation has no entry for this page: a way back. The
        // new one lists it in the settings sidebar.
        backHref={v2 ? undefined : "/settings"}
        backLabel={t("nav.account")}
      />
      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-6">
        <FormSections>
          <FormSection
            title={t("settings.appearance.themeTitle")}
            help={t("settings.appearance.themeHelp")}
          >
            <div className="flex flex-wrap items-center gap-3">
              <ThemeChoiceControl onChosen={theme.flash} />
              <SavedFlag shown={theme.shown} />
            </div>
          </FormSection>
          <FormSection
            title={t("settings.appearance.languageTitle")}
            help={t("settings.appearance.languageHelp")}
          >
            <div className="space-y-2">
              <Label htmlFor="appearance-language">{t("shell.language")}</Label>
              <div className="flex flex-wrap items-center gap-3">
                <LanguageSelect id="appearance-language" className="w-56 max-w-full" onChosen={language.flash} />
                <span className="text-xs text-[var(--color-muted-foreground)]">
                  {t("settings.appearance.languageCount", { count: LOCALES.length })}
                </span>
                <SavedFlag shown={language.shown} />
              </div>
            </div>
          </FormSection>
        </FormSections>
      </div>
    </PageShell>
  );
}
