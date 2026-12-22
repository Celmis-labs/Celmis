/**
 * Where a refused change to a channel or a route is said, apart from the
 * markup so it can be tested without a browser.
 *
 * Every write here is `require_workspace_admin` (src/api/routers/intel.py):
 * anybody else gets 403 "Requires owner/admin on this workspace". That is
 * about the person's role, not about what they typed, so it is never put
 * under a field (the Webhook URL turned red, as if the URL were wrong, and
 * read the server's English). It is said above the buttons, in the
 * person's language. Any other refusal is the server's answer about the
 * form, and stays where it was.
 */
import { classifyError } from "@/components/ui/error-sentence";

type Translate = (key: string, vars?: Record<string, string | number>) => string;

export const OWNER_OR_ADMIN_KEY = "admin.notifications.ownerOrAdminOnly";

/** A 403: the role does not allow the change. */
export function isRoleRefusal(err: unknown): boolean {
  return classifyError(err).kind === "forbidden";
}

function messageOf(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (err && typeof err === "object" && typeof (err as { message?: unknown }).message === "string") {
    return (err as { message: string }).message;
  }
  return typeof err === "string" ? err : "";
}

/** A failed save in a dialog: `form` goes above the buttons, `field` under
 *  the field the form names. One of them is set. */
export function saveFailure(err: unknown, t: Translate): { field: string | null; form: string | null } {
  if (isRoleRefusal(err)) return { field: null, form: t(OWNER_OR_ADMIN_KEY) };
  return { field: t("admin.notifications.createFailed", { message: messageOf(err) }), form: null };
}

/** A failed action (delete, test) said in one line: the role sentence for a
 *  403, the server's text otherwise. */
export function actionFailure(err: unknown, t: Translate): string {
  return isRoleRefusal(err) ? t(OWNER_OR_ADMIN_KEY) : messageOf(err);
}
