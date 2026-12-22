"use client";

/**
 * /admin/oauth-clients — OAuth 2.1 client registry.
 *
 * Public (PKCE) clients — no secret returned. Confidential clients get
 * a one-time secret display; we won't have it again after this dialog
 * closes, so users must copy it now (the dialog cannot be closed by a stray
 * click until the person says they have copied it).
 *
 * A list, the way every list is: a table, a row menu, "Register a client" in
 * the header (in the empty state instead, while there is nothing to list).
 * The explanation of how it all works is a panel opened from the header.
 */

import { useState } from "react";
import { useSession } from "next-auth/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CircleHelpIcon, PlusIcon, Trash2Icon } from "lucide-react";

import {
  oauthClientsApi, type OAuthClientRegistered, type OAuthClientSummary,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { AdminGate } from "@/components/admin-gate";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import { CodeBlock } from "@/components/ui/code-block";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SidePanel } from "@/components/ui/side-panel";
import { formatDay, sentenceCase } from "../_instance/format";

const DEFAULT_URIS = "http://localhost:9999/cb";
const DEFAULT_SCOPES = ["read:reviews"];

export default function OAuthClientsPage() {
  const token = useToken();
  const qc = useQueryClient();
  const { t, locale } = useI18n();
  const { data: session } = useSession();
  const locked = Boolean(session) && !session?.isAdmin;
  const { confirm, dialog } = useConfirm();
  const [justCreated, setJustCreated] = useState<OAuthClientRegistered | null>(null);
  const [registerOpen, setRegisterOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const list = useQuery({
    queryKey: ["oauth-clients"],
    queryFn: () => oauthClientsApi.list(token!),
    enabled: !!token && !locked,
  });

  const del = useMutation({
    mutationFn: (id: string) => oauthClientsApi.remove(token!, id),
    onSuccess: () => {
      toast.success(t("admin.oauthClients.deleteSuccess"));
      qc.invalidateQueries({ queryKey: ["oauth-clients"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const clients = list.data ?? [];
  const firstUse = list.isSuccess && clients.length === 0;
  const register = (
    <Button onClick={() => setRegisterOpen(true)}>
      <PlusIcon aria-hidden /> {t("admin.oauthClients.registerClient")}
    </Button>
  );

  const columns: DataTableColumn<OAuthClientSummary>[] = [
    {
      id: "client",
      header: t("admin.oauthClients.colClient"),
      priority: 1,
      cell: (c) => (
        <div className="min-w-0">
          <div className="truncate font-medium">{c.name}</div>
          <div className="truncate font-mono text-xs text-[var(--color-muted-foreground)]">{c.client_id}</div>
        </div>
      ),
    },
    {
      id: "type",
      header: t("admin.oauthClients.clientTypeLabel"),
      priority: 2,
      className: "w-36",
      cell: (c) => (
        <span className="inline-flex rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs">
          {sentenceCase(c.is_public ? t("admin.oauthClients.publicLabel") : t("admin.oauthClients.confidentialLabel"), locale)}
        </span>
      ),
    },
    {
      id: "redirect",
      header: t("admin.oauthClients.colRedirect"),
      priority: 4,
      cell: (c) => (
        <div className="min-w-0 max-w-[32ch] font-mono text-xs">
          {(c.redirect_uris ?? []).map((u) => (
            <div key={u} className="truncate" title={u}>{u}</div>
          ))}
        </div>
      ),
    },
    {
      id: "scopes",
      header: t("admin.oauthClients.colScopes"),
      priority: 5,
      cell: (c) => (
        <div className="flex max-w-[34ch] flex-wrap gap-1">
          {(c.allowed_scopes ?? []).map((s) => (
            <span key={s} className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 font-mono text-xs">{s}</span>
          ))}
        </div>
      ),
    },
    {
      id: "created",
      header: t("admin.oauthClients.colRegistered"),
      priority: 3,
      className: "w-36",
      cell: (c) => <span className="text-[var(--color-muted-foreground)]">{formatDay(c.created_at, locale)}</span>,
    },
  ];

  const header = (
    <PageHeader
      variant="current"
      title={t("admin.oauthClients.title")}
      description={t("admin.oauthClients.shortDescription")}
      tabs={<SectionTabs set="admin" />}
      secondary={locked ? undefined : [
        <Button key="help" variant="outline" onClick={() => setHelpOpen(true)}>
          <CircleHelpIcon aria-hidden /> {t("admin.oauthClients.helpButton")}
        </Button>,
      ]}
      primary={locked || firstUse ? undefined : register}
    />
  );

  return (
    <PageShell width="wide">
      {header}

      {/* Installation-level clients say nothing about a workspace, so the gate
          is the global-admin one, drawn as the shared locked state. */}
      <AdminGate
        look="locked"
        title={t("admin.oauthClients.title")}
        description={t("admin.oauthClients.lockedWhat")}
      >
        <DataTable
          label={t("admin.oauthClients.registeredClients")}
          columns={columns}
          rows={clients}
          rowId={(c) => c.client_id}
          rowLabel={(c) => c.name}
          cardMeta={(c) => (c.redirect_uris ?? [])[0] ?? c.client_id}
          rowMenu={(c) => [
            {
              id: "delete",
              label: t("common.delete"),
              icon: <Trash2Icon aria-hidden className="size-4" />,
              destructive: true,
              onSelect: async () => {
                const ok = await confirm({
                  title: t("admin.oauthClients.deleteConfirm", { name: c.name }),
                  subject: c.client_id,
                  confirmLabel: t("common.delete"),
                  danger: true,
                });
                if (ok) del.mutate(c.client_id);
              },
            },
          ]}
          loading={list.isLoading || !session}
          empty={
            <EmptyState
              variant="first-use"
              title={t("admin.oauthClients.emptyState")}
              description={t("admin.oauthClients.emptyDescription")}
              action={register}
            />
          }
          error={list.isError
            ? <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} />
            : undefined}
        />

        <RegisterDialog
          open={registerOpen}
          onOpenChange={setRegisterOpen}
          onCreated={(c) => {
            setRegisterOpen(false);
            setJustCreated(c);
            qc.invalidateQueries({ queryKey: ["oauth-clients"] });
          }}
        />

        {/* One-time secret display: a dialog that a stray click outside, or Esc,
            cannot close, so the "copy it now" moment is impossible to lose. */}
        <FormDialog
          open={!!justCreated}
          onOpenChange={(open) => { if (!open) setJustCreated(null); }}
          title={t("admin.oauthClients.registeredTitle")}
          description={t("admin.oauthClients.registeredDescription")}
          submitLabel={t("admin.oauthClients.close")}
          onSubmit={() => setJustCreated(null)}
          oneTimeSecret
        >
          <div className="space-y-3">
            <CodeBlock code={justCreated?.client_id ?? ""} label="client_id" />
            {justCreated?.client_secret ? (
              <>
                <Callout variant="soft" tone="warning">{t("admin.oauthClients.secretWarning")}</Callout>
                <CodeBlock code={justCreated.client_secret} label="client_secret" shownOnce />
              </>
            ) : (
              <Callout variant="soft" tone="info">{t("admin.oauthClients.noSecretBadge")}</Callout>
            )}
          </div>
        </FormDialog>

        <HelpPanel open={helpOpen} onClose={() => setHelpOpen(false)} />
        {dialog}
      </AdminGate>
    </PageShell>
  );
}


// Every scope the MCP/OAuth surface understands, with a one-line meaning.
const KNOWN_SCOPES: { value: string; descKey: string }[] = [
  { value: "read:graph", descKey: "admin.oauthClients.scope.readGraph" },
  { value: "read:groups", descKey: "admin.oauthClients.scope.readGroups" },
  { value: "write:groups", descKey: "admin.oauthClients.scope.writeGroups" },
  { value: "read:reviews", descKey: "admin.oauthClients.scope.readReviews" },
  { value: "write:reviews", descKey: "admin.oauthClients.scope.writeReviews" },
  { value: "write:policies", descKey: "admin.oauthClients.scope.writePolicies" },
  { value: "review:pr", descKey: "admin.oauthClients.scope.reviewPr" },
  { value: "admin", descKey: "admin.oauthClients.scope.admin" },
];

function ScopePicker({
  selected, onChange, id,
}: {
  selected: string[]; onChange: (next: string[]) => void; id?: string;
}) {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const visible = KNOWN_SCOPES.filter((s) =>
    s.value.includes(query.toLowerCase()) ||
    t(s.descKey).toLowerCase().includes(query.toLowerCase()));
  const toggle = (v: string) =>
    onChange(selected.includes(v) ? selected.filter((s) => s !== v) : [...selected, v]);
  return (
    <div className="space-y-2">
      <Input id={id} value={query} onChange={(e) => setQuery(e.target.value)}
        placeholder={t("admin.oauthClients.scopeSearch")} />
      <div className="max-h-44 space-y-1 overflow-y-auto rounded-lg border border-[var(--color-border)] p-2">
        {visible.map((s) => (
          <label key={s.value} className="flex cursor-pointer items-start gap-2 rounded-md px-1 py-1 text-sm hover:bg-[var(--color-accent)]">
            <Checkbox className="mt-1" checked={selected.includes(s.value)} onChange={() => toggle(s.value)} />
            <span>
              <code className="font-mono text-xs">{s.value}</code>
              <span className="block text-xs text-[var(--color-muted-foreground)]">{t(s.descKey)}</span>
            </span>
          </label>
        ))}
        {visible.length === 0 && (
          <div className="px-1 py-2 text-xs text-[var(--color-muted-foreground)]">
            {t("admin.oauthClients.scopeNoMatch")}
          </div>
        )}
      </div>
      {selected.length > 0 && (
        <p className="break-words font-mono text-xs text-[var(--color-muted-foreground)]">{selected.join(", ")}</p>
      )}
    </div>
  );
}

function RegisterDialog({
  open, onOpenChange, onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (c: OAuthClientRegistered) => void;
}) {
  const token = useToken();
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [uris, setUris] = useState(DEFAULT_URIS);
  const [scopeList, setScopeList] = useState<string[]>(DEFAULT_SCOPES);
  const [isPublic, setIsPublic] = useState(true);
  const [failure, setFailure] = useState("");

  const create = useMutation({
    mutationFn: () => oauthClientsApi.register(token!, {
      name: name.trim(),
      redirect_uris: uris.split(",").map((s) => s.trim()).filter(Boolean),
      allowed_scopes: scopeList,
      public: isPublic,
    }),
    onSuccess: (c) => {
      setName("");
      setFailure("");
      onCreated(c);
      toast.success(t("admin.oauthClients.registerSuccess"));
    },
    onError: (e: Error) => {
      const message = t("admin.oauthClients.registerError", { message: e.message });
      setFailure(message);
      toast.error(message);
    },
  });

  return (
    <FormDialog
      open={open}
      onOpenChange={(o) => { if (o) setFailure(""); onOpenChange(o); }}
      size="md"
      title={t("admin.oauthClients.registerClient")}
      description={t("admin.oauthClients.registerDialogHint")}
      submitLabel={create.isPending ? t("admin.oauthClients.registering") : t("admin.oauthClients.registerButton")}
      submitting={create.isPending}
      submitDisabled={!name.trim()}
      error={failure || undefined}
      onSubmit={() => create.mutate()}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("admin.oauthClients.nameLabel")}>
          <Input value={name} onChange={(e) => setName(e.target.value)}
                 placeholder={t("admin.oauthClients.namePlaceholder")} />
        </Field>
        <Field label={t("admin.oauthClients.clientTypeLabel")}>
          {(p) => (
            <Select
              id={p.id}
              className="w-full"
              value={isPublic ? "public" : "confidential"}
              onChange={(v) => setIsPublic(v === "public")}
              options={[
                { value: "public", label: t("admin.oauthClients.optionPublic") },
                { value: "confidential", label: t("admin.oauthClients.optionConfidential") },
              ]}
            />
          )}
        </Field>
      </div>
      <Field label={t("admin.oauthClients.redirectUrisLabel")}>
        <Input value={uris} onChange={(e) => setUris(e.target.value)} className="font-mono" />
      </Field>
      <Field label={t("admin.oauthClients.allowedScopesLabel")}>
        <ScopePicker selected={scopeList} onChange={setScopeList} />
      </Field>
    </FormDialog>
  );
}

function HelpPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useI18n();
  const section = (title: string, body: React.ReactNode) => (
    <section className="space-y-1">
      <h3 className="text-sm font-semibold">{title}</h3>
      {body}
    </section>
  );
  const text = (key: string) => (
    <p className="text-sm text-[var(--color-muted-foreground)]">{t(key)}</p>
  );
  return (
    <SidePanel open={open} onClose={onClose} title={t("admin.oauthClients.helpTitle")}>
      <div className="space-y-5">
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.oauthClients.helpIntro")}</p>
        {section(t("admin.oauthClients.helpWhatTitle"), text("admin.oauthClients.helpWhatBody"))}
        {section(
          t("admin.oauthClients.helpFlowTitle"),
          <ol className="list-decimal space-y-1 pl-5 text-sm text-[var(--color-muted-foreground)]">
            <li>{t("admin.oauthClients.helpFlow1")}</li>
            <li>{t("admin.oauthClients.helpFlow2")}</li>
            <li>{t("admin.oauthClients.helpFlow3")}</li>
            <li>{t("admin.oauthClients.helpFlow4")}</li>
          </ol>,
        )}
        {section(t("admin.oauthClients.helpTypesTitle"), text("admin.oauthClients.helpTypesBody"))}
        {section(t("admin.oauthClients.helpRedirectTitle"), text("admin.oauthClients.helpRedirectBody"))}
        {section(t("admin.oauthClients.helpScopesTitle"), text("admin.oauthClients.helpScopesBody"))}
        {section(
          t("admin.oauthClients.helpExampleTitle"),
          <>
            <CodeBlock
              label={t("admin.oauthClients.helpExampleTitle")}
              code={"claude mcp add celmis \\\n  --transport http \\\n  http://<host>/backend/mcp"}
            />
            {text("admin.oauthClients.helpExampleBody")}
          </>,
        )}
      </div>
    </SidePanel>
  );
}
