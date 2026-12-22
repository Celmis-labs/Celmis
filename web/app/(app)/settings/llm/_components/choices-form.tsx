"use client";

/**
 * The one form behind the Model choices tab.
 *
 * Each card keeps its own draft (the tab stays mounted while another tab is
 * open, so nothing is lost on a switch) and reports to the page how many
 * things it has changed and how to save or drop them. The page shows one
 * SaveBar for all of it.
 */

import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
  type Dispatch, type SetStateAction,
} from "react";
import { toast } from "sonner";

import { useT } from "@/lib/i18n";

import {
  blockingNote, dirtyCards, saveCards, totalChanges, type CardReport,
} from "./choices-draft";

export type CardHandle = { save: () => Promise<void>; discard: () => void };

type Ctx = {
  report: (id: string, r: CardReport | null) => void;
  attach: (id: string, h: CardHandle | null) => void;
  /** Opens the Providers tab. */
  goProviders: () => void;
};

const FormContext = createContext<Ctx | null>(null);
export const ChoicesFormProvider = FormContext.Provider;

export function useChoicesForm(order: string[], goProviders: () => void) {
  const t = useT();
  const [reports, setReports] = useState<Record<string, CardReport>>({});
  const [saving, setSaving] = useState(false);
  const handles = useRef(new Map<string, CardHandle>());

  const report = useCallback((id: string, r: CardReport | null) => {
    setReports((prev) => {
      const cur = prev[id];
      if (r === null) {
        if (!cur) return prev;
        const next = { ...prev };
        delete next[id];
        return next;
      }
      if (cur && cur.title === r.title && cur.count === r.count
        && cur.valid === r.valid && cur.note === r.note) return prev;
      return { ...prev, [id]: r };
    });
  }, []);
  const attach = useCallback((id: string, h: CardHandle | null) => {
    if (h) handles.current.set(id, h);
    else handles.current.delete(id);
  }, []);

  const count = totalChanges(reports);
  const note = blockingNote(order, reports);
  const canSave = count > 0 && note === null && !saving;

  const save = async () => {
    if (!canSave) return;
    setSaving(true);
    try {
      const round = await saveCards(order, reports, async (id) => {
        const h = handles.current.get(id);
        if (h) await h.save();
      });
      for (const f of round.failed) {
        toast.error(t("settings.llm.hub.saveBar.cardFailed", { title: f.title, message: f.message }));
      }
      if (round.saved.length > 0) {
        toast.success(round.failed.length > 0
          ? t("settings.llm.hub.saveBar.partial", { saved: round.saved.join(", ") })
          : t("settings.llm.hub.saveBar.savedAll", { count: round.saved.length }));
      }
    } finally {
      setSaving(false);
    }
  };

  const discard = () => {
    for (const id of dirtyCards(order, reports)) handles.current.get(id)?.discard();
  };

  const ctx = useMemo<Ctx>(() => ({ report, attach, goProviders }), [report, attach, goProviders]);
  return { ctx, count, note, canSave, saving, save, discard };
}

/** A card joins the form. `handle` may change every render; the page always
 *  calls the latest one. */
export function useChoicesCard(id: string, rep: CardReport, handle: CardHandle) {
  const ctx = useContext(FormContext);
  const latest = useRef(handle);
  useEffect(() => { latest.current = handle; });
  const { report, attach } = ctx ?? { report: undefined, attach: undefined };
  useEffect(() => {
    attach?.(id, { save: () => latest.current.save(), discard: () => latest.current.discard() });
    return () => attach?.(id, null);
  }, [id, attach]);
  useEffect(() => {
    report?.(id, { title: rep.title, count: rep.count, valid: rep.valid, note: rep.note });
  }, [id, report, rep.title, rep.count, rep.valid, rep.note]);
  useEffect(() => () => report?.(id, null), [id, report]);
}

/** Opens the Providers tab from inside a card. */
export function useGoProviders(): () => void {
  const ctx = useContext(FormContext);
  return ctx?.goProviders ?? (() => {});
}

/** A draft that starts at the saved value and follows it when it changes (a
 *  save came back), and only then: an edit to some other field leaves it be.
 *  React's "adjust state when a prop changes", during render. */
export function useSyncedState<T>(saved: T): [T, Dispatch<SetStateAction<T>>] {
  const [value, setValue] = useState<T>(saved);
  const [seen, setSeen] = useState<T>(saved);
  if (!Object.is(seen, saved)) {
    setSeen(saved);
    setValue(saved);
  }
  return [value, setValue];
}
