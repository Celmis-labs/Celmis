"use client";

import { useState } from "react";

import { PageHeader, PageShell } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { FileDrop } from "@/components/ui/file-drop";
import {
  Field, InheritNote, NumberField, SwitchRow, TextareaField, TextField,
} from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { FormSection, FormSections } from "@/components/ui/form-section";
import { Input } from "@/components/ui/input";
import { Meter, ProgressLine } from "@/components/ui/progress";
import { ProviderMark, ProviderRow } from "@/components/ui/provider-row";
import { SaveBar } from "@/components/ui/save-bar";
import { SecretField } from "@/components/ui/secret-field";
import { Stepper, type StepItem } from "@/components/ui/stepper";
import { TagInput } from "@/components/ui/tag-input";
import { TokenScopes, type TokenScope } from "@/components/ui/token-scopes";
import { useT } from "@/lib/i18n";

/**
 * Every shared component of this group in each of its states, on fixed
 * sample data, for the screenshot tests (`e2e/visual/routes.ts`). Not linked
 * from the navigation. Sample data only: this page makes no request, and
 * nothing here depends on the clock (the states that would, are forced by a
 * prop).
 */

const noop = () => {};

type ModalKind = "form" | "steps" | "confirm" | "secret" | null;

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

/** A labelled specimen: the state's name above it. */
function Specimen({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0 space-y-1.5">
      <p className="text-2xs font-medium uppercase tracking-wide text-[var(--color-muted-foreground)]">{name}</p>
      {children}
    </div>
  );
}

export default function UiKitFormsPage() {
  const t = useT();
  const [name, setName] = useState("Platform team");
  const [days, setDays] = useState("30");
  const [notes, setNotes] = useState("");
  const [newKey, setNewKey] = useState("");
  const [typingKey, setTypingKey] = useState("sample-key-0000-1111");
  const [tags, setTags] = useState(["src/**", "docs/**"]);
  const [noTags, setNoTags] = useState<string[]>([]);
  const [auto, setAuto] = useState(false);
  const [file, setFile] = useState<{ name: string; size: number } | null>(null);
  const [modal, setModal] = useState<ModalKind>(null);
  const closeModal = () => setModal(null);

  const steps: StepItem[] = [
    { id: "host", title: t("uiKit.forms.step.host"), summary: t("uiKit.forms.step.hostSummary") },
    {
      id: "token", title: t("uiKit.forms.step.token"),
      body: (
        <div className="space-y-3">
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("uiKit.forms.step.tokenBody")}</p>
          <TextField label={t("uiKit.forms.step.tokenField")} placeholder="ghp_…" readOnly value="" onChange={noop} />
        </div>
      ),
    },
    { id: "webhook", title: t("uiKit.forms.step.webhook"), optional: true },
    { id: "pick", title: t("uiKit.forms.step.pick"), lockedReason: t("uiKit.forms.step.pickLocked") },
    { id: "run", title: t("uiKit.forms.step.run") },
  ];
  const dialogSteps: StepItem[] = steps.map(({ id, title, optional, lockedReason }) => ({
    id, title, optional, lockedReason: id === "pick" ? undefined : lockedReason,
  }));

  const scopes: TokenScope[] = [
    { scope: "repo", required: true, purpose: t("uiKit.forms.scope.repo") },
    { scope: "read:org", required: true, purpose: t("uiKit.forms.scope.org") },
    { scope: "admin:repo_hook", required: false, purpose: t("uiKit.forms.scope.hook") },
    { scope: "workflow", required: false, purpose: t("uiKit.forms.scope.workflow") },
  ];

  return (
    <PageShell width="wide" className="space-y-10">
      <PageHeader title={t("uiKit.forms.title")} description={t("uiKit.forms.description")} />
      <p className="text-sm text-muted-foreground">{t("uiKit.note")}</p>

      <Block title={t("uiKit.forms.s.field")}>
        <div className="grid max-w-3xl gap-5 md:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.resting")}>
            <TextField label={t("uiKit.forms.f.name")} value={name} onChange={(e) => setName(e.target.value)} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.hint")}>
            <TextField
              label={t("uiKit.forms.f.name")}
              hint={t("uiKit.forms.f.nameHint")}
              optional
              placeholder={t("uiKit.forms.f.namePlaceholder")}
              value=""
              onChange={noop}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.error")}>
            <TextField
              label={t("uiKit.forms.f.name")}
              hint={t("uiKit.forms.f.nameHint")}
              error={t("uiKit.forms.f.nameError")}
              value="a/b"
              onChange={noop}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.disabled")}>
            <TextField label={t("uiKit.forms.f.name")} value={t("uiKit.forms.f.locked")} disabled onChange={noop} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.number")}>
            <NumberField
              label={t("uiKit.forms.f.retention")}
              unit={t("uiKit.forms.f.days")}
              hint={t("uiKit.forms.f.retentionHint")}
              value={days}
              onChange={(e) => setDays(e.target.value)}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.textarea")}>
            <TextareaField
              label={t("uiKit.forms.f.notes")}
              hint={t("uiKit.forms.f.notesHint")}
              placeholder={t("uiKit.forms.f.notesPlaceholder")}
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.secret")}>
        <div className="grid max-w-3xl gap-5 md:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.saved")}>
            <SecretField
              label={t("uiKit.forms.f.apiKey")}
              savedLast4="ab12"
              value=""
              onChange={noop}
              onRemove={noop}
              hint={t("uiKit.forms.f.apiKeyHint")}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.notSaved")}>
            <SecretField
              label={t("uiKit.forms.f.apiKey")}
              value={newKey}
              onChange={setNewKey}
              placeholder="sk-…"
              hint={t("uiKit.forms.f.apiKeyHint")}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.replacingHidden")}>
            <SecretField
              label={t("uiKit.forms.f.apiKey")}
              savedLast4="ab12"
              defaultReplacing
              value={typingKey}
              onChange={setTypingKey}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.replacingShown")}>
            <SecretField
              label={t("uiKit.forms.f.apiKey")}
              savedLast4="ab12"
              defaultReplacing
              defaultRevealed
              value="sample-key-0000-1111"
              onChange={noop}
              error={t("uiKit.forms.f.apiKeyError")}
            />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.switch")}>
        <div className="max-w-xl divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-4">
          <SwitchRow
            className="py-3"
            label={t("uiKit.forms.f.autoReview")}
            hint={t("uiKit.forms.f.autoReviewHint")}
            checked={auto}
            onCheckedChange={setAuto}
          />
          <SwitchRow className="py-3" label={t("uiKit.forms.f.autoReview")} hint={t("uiKit.forms.f.autoReviewHint")} checked onCheckedChange={noop} />
          <SwitchRow className="py-3" label={t("uiKit.forms.f.digest")} checked={false} pending onCheckedChange={noop} />
          <SwitchRow
            className="py-3"
            label={t("uiKit.forms.f.digest")}
            checked={false}
            error={t("uiKit.forms.f.switchError")}
            onCheckedChange={noop}
          />
          <SwitchRow className="py-3" label={t("uiKit.forms.f.digest")} checked disabled onCheckedChange={noop} />
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.inherit")}>
        <div className="grid max-w-3xl gap-5 md:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.differs")}>
            <Field
              label={t("uiKit.forms.f.autoReview")}
              note={
                <InheritNote
                  value={false}
                  inherited
                  format={(v) => (v ? t("uiKit.forms.f.on") : t("uiKit.forms.f.off"))}
                  onReset={noop}
                />
              }
            >
              {(p) => <Input {...p} value={t("uiKit.forms.f.off")} readOnly />}
            </Field>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.same")}>
            <Field
              label={t("uiKit.forms.f.autoReview")}
              note={<InheritNote value inherited format={() => t("uiKit.forms.f.on")} onReset={noop} />}
            >
              {(p) => <Input {...p} value={t("uiKit.forms.f.on")} readOnly />}
            </Field>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.workspace")}>
            <Field
              label={t("uiKit.forms.f.retention")}
              note={
                <InheritNote
                  value="14"
                  inherited="30"
                  source="workspace"
                  format={(v) => `${v} ${t("uiKit.forms.f.days")}`}
                  onReset={noop}
                />
              }
            >
              {(p) => <Input {...p} value="14" readOnly />}
            </Field>
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.section")}>
        <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-6">
          <FormSections>
            <FormSection title={t("uiKit.forms.sec.identity")} help={t("uiKit.forms.sec.identityHelp")}>
              <TextField label={t("uiKit.forms.f.name")} value={name} onChange={(e) => setName(e.target.value)} />
              <TextareaField label={t("uiKit.forms.f.notes")} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </FormSection>
            <FormSection title={t("uiKit.forms.sec.limits")} help={t("uiKit.forms.sec.limitsHelp")}>
              <NumberField label={t("uiKit.forms.f.retention")} unit={t("uiKit.forms.f.days")} value={days} onChange={(e) => setDays(e.target.value)} />
              <SwitchRow label={t("uiKit.forms.f.autoReview")} hint={t("uiKit.forms.f.autoReviewHint")} checked={auto} onCheckedChange={setAuto} />
            </FormSection>
          </FormSections>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.saveBar")}>
        <div className="max-w-3xl space-y-3">
          <Specimen name={t("uiKit.forms.state.unsaved3")}>
            <SaveBar dirty={3} onSave={noop} onDiscard={noop} sticky={false} passive platform="mac" />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.unsaved1")}>
            <SaveBar dirty={1} onSave={noop} onDiscard={noop} sticky={false} passive platform="other" />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.saving")}>
            <SaveBar dirty={3} saving onSave={noop} onDiscard={noop} sticky={false} passive platform="mac" />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.saveFailed")}>
            <SaveBar dirty={3} error={t("uiKit.forms.saveError")} onSave={noop} onDiscard={noop} sticky={false} passive platform="mac" />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.confirm")}>
        <div className="grid gap-6 lg:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.confirmPlain")}>
            <ConfirmDialog
              inline
              open
              onConfirm={noop}
              onCancel={noop}
              options={{
                title: t("uiKit.forms.confirm.plainTitle"),
                description: t("uiKit.forms.confirm.plainBody"),
                confirmLabel: t("uiKit.forms.confirm.plainOk"),
              }}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.confirmNamed")}>
            <ConfirmDialog
              inline
              open
              onConfirm={noop}
              onCancel={noop}
              options={{
                title: t("uiKit.forms.confirm.namedTitle"),
                description: t("uiKit.forms.confirm.namedBody"),
                subject: "acme/api",
                consequences: [
                  t("uiKit.forms.confirm.c1"),
                  t("uiKit.forms.confirm.c2"),
                  t("uiKit.forms.confirm.c3"),
                ],
                confirmLabel: t("uiKit.forms.confirm.namedOk"),
                danger: true,
              }}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.confirmTyped")}>
            <ConfirmDialog
              inline
              open
              onConfirm={noop}
              onCancel={noop}
              options={{
                title: t("uiKit.forms.confirm.namedTitle"),
                description: t("uiKit.forms.confirm.namedBody"),
                subject: "acme/api",
                consequences: [t("uiKit.forms.confirm.c1")],
                typedConfirmation: "acme/api",
                confirmLabel: t("uiKit.forms.confirm.namedOk"),
                danger: true,
              }}
            />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.dialog")}>
        <div className="grid gap-6 lg:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.dialogRest")}>
            <FormDialog
              inline
              open
              onOpenChange={noop}
              title={t("uiKit.forms.dialog.title")}
              description={t("uiKit.forms.dialog.description")}
              submitLabel={t("uiKit.forms.dialog.create")}
              onSubmit={noop}
            >
              <TextField label={t("uiKit.forms.f.name")} value={name} onChange={(e) => setName(e.target.value)} />
              <TagInput
                aria-label={t("uiKit.forms.f.patterns")}
                value={tags}
                onChange={setTags}
                mono
              />
            </FormDialog>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.dialogSubmitting")}>
            <FormDialog
              inline
              open
              onOpenChange={noop}
              title={t("uiKit.forms.dialog.title")}
              description={t("uiKit.forms.dialog.description")}
              submitLabel={t("uiKit.forms.dialog.create")}
              submitting
              onSubmit={noop}
            >
              <TextField label={t("uiKit.forms.f.name")} value="Platform team" onChange={noop} />
              <TextareaField label={t("uiKit.forms.f.notes")} rows={2} value="" onChange={noop} />
            </FormDialog>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.dialogError")}>
            <FormDialog
              inline
              open
              onOpenChange={noop}
              title={t("uiKit.forms.dialog.title")}
              submitLabel={t("uiKit.forms.dialog.create")}
              error={t("uiKit.forms.dialog.error")}
              onSubmit={noop}
            >
              <TextField label={t("uiKit.forms.f.name")} value="Platform team" error={t("uiKit.forms.f.nameError")} onChange={noop} />
            </FormDialog>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.dialogSecret")}>
            <FormDialog
              inline
              open
              onOpenChange={noop}
              title={t("uiKit.forms.dialog.secretTitle")}
              description={t("uiKit.forms.dialog.secretBody")}
              submitLabel=""
              onSubmit={noop}
              oneTimeSecret
            >
              <CodeBlock code="clm_live_9f3a1c0d5e7b42a8b6d1" label={t("uiKit.forms.code.token")} shownOnce />
            </FormDialog>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.dialogSecretAck")}>
            <FormDialog
              inline
              open
              onOpenChange={noop}
              title={t("uiKit.forms.dialog.secretTitle")}
              description={t("uiKit.forms.dialog.secretBody")}
              submitLabel=""
              onSubmit={noop}
              oneTimeSecret
              defaultAcknowledged
            >
              <CodeBlock code="clm_live_9f3a1c0d5e7b42a8b6d1" label={t("uiKit.forms.code.token")} shownOnce />
            </FormDialog>
          </Specimen>
        </div>
        <Specimen name={t("uiKit.forms.state.dialogSteps")}>
          <div className="max-w-[640px]">
            <FormDialog
              inline
              open
              size="md"
              onOpenChange={noop}
              title={t("uiKit.forms.dialog.stepsTitle")}
              description={t("uiKit.forms.dialog.stepsDescription")}
              submitLabel={t("uiKit.forms.dialog.next")}
              onBack={noop}
              onSubmit={noop}
            >
              <Stepper orientation="horizontal" steps={dialogSteps} current="token" label={t("uiKit.forms.dialog.stepsTitle")} />
              <TextField label={t("uiKit.forms.step.tokenField")} placeholder="ghp_…" value="" onChange={noop} hint={t("uiKit.forms.step.tokenBody")} />
            </FormDialog>
          </div>
        </Specimen>
      </Block>

      <Block title={t("uiKit.forms.s.modal")}>
        <p className="text-sm text-muted-foreground">{t("uiKit.forms.modal.hint")}</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setModal("form")}>{t("uiKit.forms.modal.open.form")}</Button>
          <Button variant="outline" onClick={() => setModal("steps")}>{t("uiKit.forms.modal.open.steps")}</Button>
          <Button variant="outline" onClick={() => setModal("confirm")}>{t("uiKit.forms.modal.open.confirm")}</Button>
          <Button variant="outline" onClick={() => setModal("secret")}>{t("uiKit.forms.modal.open.secret")}</Button>
        </div>
        <FormDialog
          open={modal === "form"}
          onOpenChange={(o) => { if (!o) closeModal(); }}
          title={t("uiKit.forms.dialog.title")}
          description={t("uiKit.forms.dialog.description")}
          submitLabel={t("uiKit.forms.dialog.create")}
          onSubmit={closeModal}
        >
          <TextField label={t("uiKit.forms.f.name")} value={name} onChange={(e) => setName(e.target.value)} />
        </FormDialog>
        <FormDialog
          open={modal === "steps"}
          onOpenChange={(o) => { if (!o) closeModal(); }}
          size="md"
          title={t("uiKit.forms.dialog.stepsTitle")}
          description={t("uiKit.forms.dialog.stepsDescription")}
          submitLabel={t("uiKit.forms.dialog.next")}
          onBack={closeModal}
          onSubmit={closeModal}
        >
          <Stepper orientation="horizontal" steps={dialogSteps} current="token" label={t("uiKit.forms.dialog.stepsTitle")} />
          <TextField label={t("uiKit.forms.step.tokenField")} placeholder="ghp_…" value="" onChange={noop} hint={t("uiKit.forms.step.tokenBody")} />
        </FormDialog>
        <ConfirmDialog
          open={modal === "confirm"}
          onConfirm={closeModal}
          onCancel={closeModal}
          options={{
            title: t("uiKit.forms.confirm.namedTitle"),
            description: t("uiKit.forms.confirm.namedBody"),
            subject: "acme/api",
            consequences: [t("uiKit.forms.confirm.c1")],
            typedConfirmation: "acme/api",
            confirmLabel: t("uiKit.forms.confirm.namedOk"),
            danger: true,
          }}
        />
        <FormDialog
          open={modal === "secret"}
          onOpenChange={(o) => { if (!o) closeModal(); }}
          title={t("uiKit.forms.dialog.secretTitle")}
          description={t("uiKit.forms.dialog.secretBody")}
          submitLabel=""
          onSubmit={noop}
          oneTimeSecret
        >
          <CodeBlock code="clm_live_9f3a1c0d5e7b42a8b6d1" label={t("uiKit.forms.code.token")} shownOnce />
        </FormDialog>
      </Block>

      <Block title={t("uiKit.forms.s.stepper")}>
        <div className="grid gap-8 lg:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.vertical")}>
            <Stepper steps={steps} current="token" label={t("uiKit.forms.s.stepper")} onChange={noop} />
          </Specimen>
          <div className="space-y-6">
            <Specimen name={t("uiKit.forms.state.horizontal")}>
              <Stepper orientation="horizontal" steps={dialogSteps} current="webhook" label={t("uiKit.forms.s.stepper")} />
            </Specimen>
            <Specimen name={t("uiKit.forms.state.verticalLast")}>
              <Stepper
                steps={steps.map((s) => ({ ...s, summary: s.summary ?? t("uiKit.forms.step.hostSummary"), lockedReason: undefined }))}
                current="run"
                label={t("uiKit.forms.s.stepper")}
                onChange={noop}
              />
            </Specimen>
          </div>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.code")}>
        <div className="grid max-w-3xl gap-5">
          <Specimen name={t("uiKit.forms.state.resting")}>
            <CodeBlock code="npx celmis connect --url https://celmis.example.com" label={t("uiKit.forms.code.command")} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.copied")}>
            <CodeBlock code="https://celmis.example.com/hooks/ingest/7c1d9" label={t("uiKit.forms.code.url")} defaultCopied />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.longLine")}>
            <CodeBlock
              code={'curl -sS -X POST https://celmis.example.com/api/v1/hooks/ingest/7c1d9e5a3b2f4a60b8c1d2e3f4a5b6c7 -H "Content-Type: application/json" -d \'{"event":"push","ref":"refs/heads/main"}\''}
              label={t("uiKit.forms.code.command")}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.shownOnce")}>
            <CodeBlock code="clm_live_9f3a1c0d5e7b42a8b6d1" label={t("uiKit.forms.code.token")} shownOnce />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.progress")}>
        <div className="grid max-w-3xl gap-6">
          <Specimen name={t("uiKit.forms.state.determinate")}>
            <ProgressLine sentence={t("uiKit.forms.progress.indexing", { done: 2, total: 5 })} value={2} max={5} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.estimateLink")}>
            <ProgressLine
              sentence={t("uiKit.forms.progress.indexing", { done: 4, total: 5 })}
              value={4}
              max={5}
              estimate={t("uiKit.forms.progress.estimate")}
              link={{ href: "/ui-kit/forms", label: t("uiKit.forms.progress.job") }}
            />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.indeterminate")}>
            <ProgressLine
              sentence={t("uiKit.forms.progress.generating")}
              link={{ href: "/ui-kit/forms", label: t("uiKit.forms.progress.job") }}
            />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.meter")}>
        <div className="grid max-w-3xl gap-6 md:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.ok")}>
            <Meter label={t("uiKit.forms.meter.chars")} value={1200} limit={3000} unit={t("uiKit.forms.meter.charsUnit")} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.warning")}>
            <Meter label={t("uiKit.forms.meter.budget")} value={412} limit={500} unit={t("uiKit.forms.meter.budgetUnit")} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.limit")}>
            <Meter label={t("uiKit.forms.meter.seats")} value={25} limit={25} unit={t("uiKit.forms.meter.seatsUnit")} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.over")}>
            <Meter label={t("uiKit.forms.meter.chars")} value={3140} limit={3000} unit={t("uiKit.forms.meter.charsUnit")} />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.file")}>
        <div className="grid max-w-3xl gap-5 md:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.empty")}>
            <FileDrop value={file} onChange={(f) => setFile(f ? { name: f.name, size: f.size } : null)} accept=".zip,.tar.gz" maxSize={50_000_000} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.dragOver")}>
            <FileDrop value={null} onChange={noop} accept=".zip,.tar.gz" maxSize={50_000_000} dragging />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.chosen")}>
            <FileDrop value={{ name: "acme-api-main.zip", size: 14_200_000 }} onChange={noop} accept=".zip,.tar.gz" maxSize={50_000_000} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.error")}>
            <FileDrop value={null} onChange={noop} accept=".zip,.tar.gz" maxSize={50_000_000} error={t("uiKit.forms.file.sampleError")} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.buttonForm")}>
            <FileDrop variant="button" value={null} onChange={noop} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.buttonChosen")}>
            <FileDrop variant="button" value={{ name: "stack-trace.txt", size: 8_400 }} onChange={noop} />
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.tags")}>
        <div className="grid max-w-3xl gap-5 md:grid-cols-2">
          <Specimen name={t("uiKit.forms.state.empty")}>
            <Field label={t("uiKit.forms.f.patterns")} hint={t("uiKit.forms.f.patternsHint")}>
              <TagInput
                value={noTags}
                onChange={setNoTags}
                mono
                placeholder={t("uiKit.forms.f.patternsPlaceholder")}
                presets={["src/**", "docs/**", "*.md"]}
              />
            </Field>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.filled")}>
            <Field label={t("uiKit.forms.f.patterns")} hint={t("uiKit.forms.f.patternsHint")}>
              <TagInput
                value={tags}
                onChange={setTags}
                mono
                presets={["src/**", "docs/**", "*.md"]}
              />
            </Field>
          </Specimen>
          <Specimen name={t("uiKit.forms.state.error")}>
            <Field label={t("uiKit.forms.f.patterns")} error={t("uiKit.forms.f.patternsError")}>
              <TagInput value={["[bad"]} onChange={noop} mono />
            </Field>
          </Specimen>
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.provider")}>
        <div className="grid max-w-3xl gap-3">
          <ProviderRow
            mark={<ProviderMark provider="github" initials="GH" />}
            name="GitHub"
            state="connected"
            detail={t("uiKit.forms.provider.connectedDetail")}
            menu={[
              { label: t("uiKit.forms.provider.test"), onSelect: noop },
              { label: t("uiKit.forms.provider.reconnect"), onSelect: noop },
              { label: t("uiKit.forms.provider.disconnect"), onSelect: noop, danger: true },
            ]}
          />
          <ProviderRow
            mark={<ProviderMark provider="gitlab" initials="GL" />}
            name="GitLab"
            state="disconnected"
            detail={t("uiKit.forms.provider.notConnectedDetail")}
            action={{ label: t("uiKit.forms.provider.connect"), onClick: noop, variant: "default" }}
          />
          <ProviderRow
            mark={<ProviderMark provider="bitbucket" initials="BB" />}
            name="Bitbucket"
            state="expired"
            detail={t("uiKit.forms.provider.expiredDetail")}
            action={{ label: t("uiKit.forms.provider.reconnect"), onClick: noop }}
          />
          <ProviderRow
            mark={<ProviderMark provider="jira" initials="Jira" />}
            name="Jira"
            state="failed"
            detail={t("uiKit.forms.provider.failedDetail")}
            action={{ label: t("uiKit.forms.provider.test"), onClick: noop, loading: true }}
          />
          <ProviderRow
            mark={<ProviderMark provider="openai" initials="OA" />}
            name={t("uiKit.forms.provider.modelName")}
            state="connected"
            detail={t("uiKit.forms.provider.modelDetail")}
            action={{ label: t("uiKit.forms.provider.test"), onClick: noop }}
          />
        </div>
      </Block>

      <Block title={t("uiKit.forms.s.scopes")}>
        <div className="grid max-w-3xl gap-4">
          <Specimen name={t("uiKit.forms.state.collapsed")}>
            <TokenScopes scopes={scopes} title={t("uiKit.forms.scope.title")} />
          </Specimen>
          <Specimen name={t("uiKit.forms.state.expanded")}>
            <TokenScopes scopes={scopes} title={t("uiKit.forms.scope.title")} defaultOpen />
          </Specimen>
        </div>
      </Block>
    </PageShell>
  );
}
