/**
 * The timing of a search box whose text also lives in the URL.
 *
 * Writing every keystroke to the URL and reading the text back from it loses
 * letters when someone types fast: the URL answers a beat late with an older
 * value and overwrites what has been typed since. So the box keeps its own
 * text, the URL gets it after a pause, and the URL only reaches the box when
 * nothing typed is waiting to be written (Clear all, Back).
 *
 * Plain class, no React and no timers: the hook (`use-search-box.ts`) owns
 * the timer and asks this what to do, so the rules can be tested in node.
 */
export const SEARCH_PAUSE_MS = 250;

export class SearchBoxSync {
  private text: string;
  private pending = false;
  private lastUrl: string;

  constructor(initial = "") {
    this.text = initial;
    this.lastUrl = initial;
  }

  /** The person typed. The text now waits for its pause. */
  type(text: string): void {
    this.text = text;
    this.pending = true;
  }

  /** The pause is over: what to write to the URL, or null when nothing is
   *  waiting (or the URL already says it). */
  take(): string | null {
    if (!this.pending) return null;
    this.pending = false;
    if (this.text === this.lastUrl) return null;
    return this.text;
  }

  /** Something is typed and not written yet. */
  get waiting(): boolean {
    return this.pending;
  }

  /** The URL's value changed (or was read for the first time). Returns the
   *  text the box must now show, or null to leave the box alone. */
  fromUrl(url: string): string | null {
    if (url === this.lastUrl) return null;
    this.lastUrl = url;
    if (this.pending) return null;
    if (url === this.text) return null;
    this.text = url;
    return url;
  }
}
