import {
  BotIcon, BrainIcon, CpuIcon, DatabaseIcon, FilterIcon, MessageSquareTextIcon, ScrollTextIcon,
  SettingsIcon, SparklesIcon, TerminalIcon, TextQuoteIcon, WrenchIcon,
} from "lucide-react";

import type { SectionId } from "@/lib/review-settings-routes";

/** One icon per section, shared by the section list and the section heading. */
export const SECTION_ICON: Record<SectionId, typeof SettingsIcon> = {
  general: SettingsIcon,
  categories: BotIcon,
  filters: FilterIcon,
  models: CpuIcon,
  prompts: SparklesIcon,
  summary: TextQuoteIcon,
  rules: ScrollTextIcon,
  messages: MessageSquareTextIcon,
  commands: TerminalIcon,
  learning: BrainIcon,
  advanced: WrenchIcon,
  delivery: DatabaseIcon,
};
