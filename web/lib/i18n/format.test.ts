import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { formatMessage, pluralForms } from "./format";
import { LOCALES } from "./locales";

const MESSAGES = join(__dirname, "messages");
const dict = (locale: string): Record<string, string> =>
  JSON.parse(readFileSync(join(MESSAGES, `${locale}.json`), "utf-8"));

/** Every plural block of a message: the value it counts and its forms. */
function blocks(message: string): { name: string; forms: string[] }[] {
  const out: { name: string; forms: string[] }[] = [];
  const head = /\{\s*(\w+)\s*,\s*plural\s*,/g;
  let m: RegExpExecArray | null;
  while ((m = head.exec(message))) {
    let depth = 0;
    let end = m.index;
    for (; end < message.length; end++) {
      if (message[end] === "{") depth++;
      else if (message[end] === "}" && --depth === 0) break;
    }
    const forms = pluralForms(message.slice(m.index + m[0].length, end));
    expect(forms, `unreadable plural block in: ${message}`).not.toBeNull();
    out.push({ name: m[1], forms: [...forms!.keys()].sort() });
  }
  return out;
}

describe("formatMessage", () => {
  it("fills {name} as before and leaves a name with no value on screen", () => {
    expect(formatMessage("{a} and {b}", { a: 1 }, "en")).toBe("1 and {b}");
    expect(formatMessage("no values {a}", undefined, "en")).toBe("no values {a}");
    expect(formatMessage('{"json": {a}}', { a: 2 }, "en")).toBe('{"json": 2}');
    expect(formatMessage("a { b {c}", { c: 3 }, "en")).toBe("a { b 3");
    expect(formatMessage("# stays # outside a plural", { n: 1 }, "en")).toBe("# stays # outside a plural");
  });

  it("picks the form by the language's rules, with # as the count", () => {
    const msg = "{n, plural, one {# file} few {# files (few)} many {# files (many)} other {# files}}";
    expect(formatMessage(msg, { n: 1 }, "en")).toBe("1 file");
    expect(formatMessage(msg, { n: 2 }, "en")).toBe("2 files");
    expect(formatMessage(msg, { n: 2 }, "uk")).toBe("2 files (few)");
    expect(formatMessage(msg, { n: 5 }, "uk")).toBe("5 files (many)");
    expect(formatMessage(msg, { n: 21 }, "uk")).toBe("21 file");
    expect(formatMessage(msg, { n: 1 }, "ja")).toBe("1 files");
  });

  it("prefers an exact match, falls back to other, and fills names inside a form", () => {
    const msg = "{n, plural, =0 {none in {where}} one {# in {where}} other {# in {where}}}";
    expect(formatMessage(msg, { n: 0, where: "x" }, "en")).toBe("none in x");
    expect(formatMessage(msg, { n: 3, where: "x" }, "en")).toBe("3 in x");
    expect(formatMessage("{n, plural, other {# things}}", { n: 1 }, "en")).toBe("1 things");
  });

  it("leaves a plural block whose count is missing as written", () => {
    const msg = "{n, plural, one {# file} other {# files}}";
    expect(formatMessage(msg, { m: 1 }, "en")).toBe(msg);
    expect(formatMessage(msg, { n: "lots" }, "en")).toBe(msg);
  });
});

describe("plural blocks in the message files", () => {
  it("are read from all sixteen files", () => {
    const files = readdirSync(MESSAGES).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));
    expect(files.sort()).toEqual([...LOCALES].sort());
  });

  it.each(LOCALES)("%s: every block has exactly its language's plural categories", (locale) => {
    const want = [...new Intl.PluralRules(locale).resolvedOptions().pluralCategories].sort();
    const wrong: string[] = [];
    for (const [key, message] of Object.entries(dict(locale))) {
      for (const b of blocks(message)) {
        const cats = b.forms.filter((f) => !f.startsWith("="));
        if (cats.join() !== want.join()) wrong.push(`${key} {${b.name}}: ${cats.join()} (want ${want.join()})`);
      }
    }
    expect(wrong).toEqual([]);
  });

  it.each(LOCALES)("%s: a message English pluralises is pluralised too", (locale) => {
    const en = dict("en");
    const other = dict(locale);
    const flat = Object.keys(en).filter((k) => blocks(en[k]).length > 0 && blocks(other[k] ?? "").length === 0);
    expect(flat).toEqual([]);
  });
});

describe("the Software Factory's counts", () => {
  const say = (locale: string, key: string, vars: Record<string, number>) =>
    formatMessage(dict(locale)[key], vars, locale);

  // One sentence every language counts the same way, for 1, 2 and 5, which
  // between them reach every category an integer can (and 20 for Romanian,
  // whose "de" form starts there).
  const covers: Record<string, [string, string, string]> = {
    en: ["A trial key covers 1 task and 1 day.", "A trial key covers 2 tasks and 2 days.", "A trial key covers 5 tasks and 5 days."],
    uk: ["Пробний ключ дає 1 задачу та 1 день.", "Пробний ключ дає 2 задачі та 2 дні.", "Пробний ключ дає 5 задач та 5 днів."],
    pl: ["Klucz próbny obejmuje 1 zadanie i 1 dzień.", "Klucz próbny obejmuje 2 zadania i 2 dni.", "Klucz próbny obejmuje 5 zadań i 5 dni."],
    cs: ["Zkušební klíč pokrývá 1 úkol a 1 den.", "Zkušební klíč pokrývá 2 úkoly a 2 dny.", "Zkušební klíč pokrývá 5 úkolů a 5 dní."],
    sk: ["Skúšobný kľúč pokrýva 1 úlohu a 1 deň.", "Skúšobný kľúč pokrýva 2 úlohy a 2 dni.", "Skúšobný kľúč pokrýva 5 úloh a 5 dní."],
    de: ["Ein Testschlüssel umfasst 1 Aufgabe und 1 Tag.", "Ein Testschlüssel umfasst 2 Aufgaben und 2 Tage.", "Ein Testschlüssel umfasst 5 Aufgaben und 5 Tage."],
    nl: ["Een proefsleutel dekt 1 taak en 1 dag.", "Een proefsleutel dekt 2 taken en 2 dagen.", "Een proefsleutel dekt 5 taken en 5 dagen."],
    es: ["Una clave de prueba cubre 1 tarea y 1 día.", "Una clave de prueba cubre 2 tareas y 2 días.", "Una clave de prueba cubre 5 tareas y 5 días."],
    fr: ["Une clé d'essai couvre 1 tâche et 1 jour.", "Une clé d'essai couvre 2 tâches et 2 jours.", "Une clé d'essai couvre 5 tâches et 5 jours."],
    it: ["Una chiave di prova copre 1 attività e 1 giorno.", "Una chiave di prova copre 2 attività e 2 giorni.", "Una chiave di prova copre 5 attività e 5 giorni."],
    pt: ["Uma chave de teste cobre 1 tarefa e 1 dia.", "Uma chave de teste cobre 2 tarefas e 2 dias.", "Uma chave de teste cobre 5 tarefas e 5 dias."],
    ro: ["O cheie de probă acoperă 1 sarcină și 1 zi.", "O cheie de probă acoperă 2 sarcini și 2 zile.", "O cheie de probă acoperă 5 sarcini și 5 zile."],
    tr: ["Bir deneme anahtarı 1 görevi ve 1 günü kapsar.", "Bir deneme anahtarı 2 görevi ve 2 günü kapsar.", "Bir deneme anahtarı 5 görevi ve 5 günü kapsar."],
    ja: ["トライアルキーでタスク 1 件、1 日間が使えます。", "トライアルキーでタスク 2 件、2 日間が使えます。", "トライアルキーでタスク 5 件、5 日間が使えます。"],
    ko: ["체험 키는 작업 1건과 1일을 포함합니다.", "체험 키는 작업 2건과 2일을 포함합니다.", "체험 키는 작업 5건과 5일을 포함합니다."],
    zh: ["试用密钥包含 1 个任务和 1 天。", "试用密钥包含 2 个任务和 2 天。", "试用密钥包含 5 个任务和 5 天。"],
  };

  it("pins a trial key's sentence in every language for 1, 2 and 5", () => {
    expect(Object.keys(covers).sort()).toEqual([...LOCALES].sort());
    for (const [locale, forms] of Object.entries(covers)) {
      expect([1, 2, 5].map((n) => say(locale, "factory.none.trial", { tasks: n, days: n })), locale).toEqual(forms);
    }
    expect(say("ro", "factory.none.trial", { tasks: 20, days: 20 }))
      .toBe("O cheie de probă acoperă 20 de sarcini și 20 de zile.");
  });

  it("says one repository at the default trial limit of 1", () => {
    expect(say("en", "factory.new.repoCap", { limit: 1, used: 1 })).toMatch(
      /^This trial covers 1 repository across the whole installation, and 1 is in use\./,
    );
    expect(say("en", "factory.new.repoCap", { limit: 5, used: 2 })).toMatch(
      /^This trial covers 5 repositories across the whole installation, and 2 are in use\./,
    );
    expect(say("en", "factory.new.repoOver", { used: 1, limit: 0 })).toMatch(/already counts 1 repository,/);
    expect(say("en", "factory.trial.repos", { used: 1, limit: 1 })).toBe("1 of 1 repository in use");
    expect(say("en", "factory.trial.tasks", { used: 1, limit: 2 })).toBe("1 of 2 tasks used");
    expect(say("en", "factory.new.taskCap", { used: 0, limit: 1 })).toBe("0 of 1 trial task used.");
    expect(say("en", "factory.exhausted.body", { used: 1 })).toMatch(/^1 task used;/);
  });

  it("declines the Ukrainian noun for 1, 2 and 5", () => {
    expect([1, 2, 5].map((n) => say("uk", "factory.new.repoCap", { limit: n, used: n }).split(". ")[0])).toEqual([
      "Пробний доступ охоплює 1 репозиторій на всю інсталяцію, використовується 1",
      "Пробний доступ охоплює 2 репозиторії на всю інсталяцію, використовуються 2",
      "Пробний доступ охоплює 5 репозиторіїв на всю інсталяцію, використовується 5",
    ]);
    expect([1, 2, 5].map((n) => say("uk", "factory.new.repoOver", { used: n, limit: 0 }).split(",")[0])).toEqual([
      "Ця інсталяція вже рахує 1 репозиторій",
      "Ця інсталяція вже рахує 2 репозиторії",
      "Ця інсталяція вже рахує 5 репозиторіїв",
    ]);
    expect([1, 2, 5].map((n) => say("uk", "factory.trial.repos", { used: 1, limit: n }))).toEqual([
      "у користуванні 1 з 1 репозиторію",
      "у користуванні 1 з 2 репозиторіїв",
      "у користуванні 1 з 5 репозиторіїв",
    ]);
  });

  it.each(LOCALES)("%s: no count key leaves a brace or a # on screen", (locale) => {
    const vars = { used: 3, limit: 2, tasks: 2, days: 14, date: 7 };
    for (const key of [
      "factory.new.repoCap", "factory.new.repoOver", "factory.new.taskCap", "factory.none.trial",
      "factory.exhausted.body", "factory.trial.tasks", "factory.trial.repos",
    ]) {
      const out = say(locale, key, vars);
      expect(out, `${locale} ${key}`).not.toMatch(/[{}#]/);
    }
  });
});
