# Knowledge cards

Celmis writes documentation from the code: one note per module, feature or
integration. A team often keeps knowledge that is not in the code: how a
business process runs, why a decision was made, what a term means in this
company, how a process moves to a new system. Write those as markdown files
with front matter and import them. They go into the same documentation as the
generated notes. Search, Q&A, the web page and the MCP `docs` tool then read
both, and each one shows its status.

## A card

```markdown
---
type: process
id: proc-order-reserve
status: verified
domain: sales
author: Olena
lang: uk
tags: [reserve, stock]
objects_1c: [Документ.ЗаказКлиента, РегистрНакопления.ТоварыВРезерве]
source: erp@3f2c1a9
related: [proc-order-ship]
replaces: [modules/sales]
owner: ops
migration: {target: frappe, wave: 2}
---
# Reserving goods for an order

When a customer order is posted, …
```

Celmis reads these keys. Every other key is kept as written.

| Key | What Celmis does with it |
|---|---|
| `type` | Any word: `process`, `decision`, `glossary`, `migration` and so on. Defaults to `note`. Five words belong to the generator (`module`, `feature`, `integration`, `overview`, `security`), so a card that uses one is stored as `kb-<type>` and the import warns about it. |
| `id` | The card's name in links and in `docs path=<id>`. Defaults to the file name; when another card already has that name (several `README.md` in different folders), to the path: `design/logo/README.md` → `design-logo-readme`, and the shallowest file keeps the plain name. A written `id` wins over a derived one. Two cards with the same written id in one import: the second is skipped. |
| `status` | `draft`, `verified` or `needs-review`. Defaults to `draft`. Spellings such as `Verified`, `needs_review` and their Ukrainian and Russian equivalents are accepted. `verified` in the file is a request: the card reads as verified only after a person verifies it in Celmis (see below). |
| `domain`, `author`, `lang`, `tags` | Filters. |
| `objects_1c` (or `objects`) | The 1C objects the card is about. See below. |
| `source` | `repo@<commit>` or a bare commit: the revision of the configuration the card was written against. |
| `related` | Ids or paths of other cards. These become links. |
| `replaces` | Generated notes the card supersedes, e.g. `modules/sales`. A **verified** card hides them from search answers. |

The front matter must be a YAML mapping of at most 16,000 characters. YAML
anchors and aliases are refused. Lists hold at most 200 entries and a value at
most 500 characters.

### Status is part of the answer

- Only `verified` counts as checked. Every list line, search hit and MCP answer
  carries the status, so a draft is never read as a fact.
- Search puts verified cards first, generated notes next, then cards marked
  `needs-review`, then drafts.
- A card is downgraded to `needs-review` automatically when it goes stale (see
  below). The card's file keeps the status it was written with. The web panel
  shows both.

### A person verifies a card

The author of a card cannot make it read as verified. `status: verified` in the
file is what the author asks for. The card reads as `draft` until a person with
the `editor` role or higher opens it on **Documentation** and clicks **Verify**.
That person must be signed in to the web app; no API or MCP token can verify a
card. So an agent that writes or updates a card never marks it as checked.

A verification belongs to the text the person read. When the card's text
changes, for example after the next import of the folder, the card reads as
`needs-review` until someone verifies it again. **Remove verification** takes it
back. Both appear in the change log (`docs changed_since=`) with the person's
email.

Cards that read as verified before this rule existed keep their status for
their current text. Their next change asks for a review.

### 1C objects

Write an object as `Type.Name` in any of these forms:

| Written | Stored as |
|---|---|
| `Документ.ЗаказКлиента` | `Documents.ЗаказКлиента` |
| `Document.ЗаказКлиента` | `Documents.ЗаказКлиента` |
| `Documents.ЗаказКлиента` | `Documents.ЗаказКлиента` |
| `РегистрНакопления.ТоварыВРезерве` | `AccumulationRegisters.ТоварыВРезерве` |
| `Справочник.Номенклатура.Форма.ФормаЭлемента` | `Catalogs.Номенклатура` (the object, not its form) |

The type word can be Russian or English, singular or plural, in any case. It is
the same list the 1C graph uses. A name without a type (`ЗаказКлиента`) is not
an object: it is kept and reported as "not a 1C object name". The stored form
is what the graph and the filters use, so `object=Document.X` finds a card
written with `Документ.X`.

At import time, choose the **1C configuration to check against**: a 1C
repository of the same workspace. Every object is looked up in its graph, and
the import report lists the objects that are not there.

### Staleness

A card with `source: <repo>@<commit>` and `objects_1c` is compared with the
configuration's history. If `git diff <commit>..HEAD` touches a file that
belongs to one of the card's objects (its XML, a module, a form), the card is
**stale**. It then reads `needs-review`, and the panel names the objects that
changed.

The check runs at import time and again after every index of the
configuration, so a push to the configuration flags its cards without anyone
re-importing them. It cannot always be done, and then the reason is shown:

- the configuration was uploaded as an archive and has no history;
- the commit is not in the clone (too old for the shallow history, or on
  another branch);
- the card has no `source` commit, or names no objects.

## Importing

On **Documentation**, pick the repository, click **Import cards**, then do one
of the following:

- **Files**: drop `.md` files or a `.zip`. Folders inside the zip are kept
  under `kb/`. By default the upload adds and updates cards and removes none.
  Tick **The upload is the whole knowledge base** to remove the imported
  cards it does not carry.
- **From this repository**: the markdown under a folder of the repository
  itself (for example `docs/kb`). With **Import again after every push**,
  every index of the repository re-imports it, the same as the webhook
  re-indexes code. A card deleted from the folder disappears from the
  documentation.

Importing needs the `member` role or higher. Viewers read the cards.
An agent can run the same import through the `import_repo_docs` tool on `/mcp`
with the scope `write:docs` (role member or higher; `write:repos` includes it). When
you connect the agent through the browser, the consent page offers it ticked, so there
is no token to make:
`import_repo_docs repo=<repo> prefix=docs/kb follow=true`. It is refused for
a repository outside the token's list, or one the token's owner may not read. An import
writes only changed cards; an unchanged card is neither rewritten nor
re-embedded. The report lists what was created, changed, removed and skipped
(with the reason), the missing objects, and the stale cards.

### Importing without anybody asking

An installation can make a repository's own markdown its knowledge base by itself.
Set `KB_AUTO_IMPORT_PREFIX` to the folders to look in, first match wins, for example
`docs/kb,docs`. After every index, a repository that has no knowledge base yet and has
markdown in one of these folders is imported and followed, as if a person had run the
import with that folder. The binding then reads `by: auto`; later imports read `by: sync`.

- Nothing happens for a repository that already has a knowledge base, whatever its
  source: an uploaded one is not replaced.
- Removing the knowledge base is final for the automatic import: a marker in the
  vault (`.celmis_kb_auto_off.json`) keeps it from coming back. An import by hand
  still works.
- A repository registered in more than one workspace is not imported.
- Empty (the default): only an explicit import connects a folder.

The limits: 3,000 files, 1 MB per file, 50 MB per upload. Paths that leave the
folder, hidden folders, `__MACOSX`, links and files that are not markdown are
skipped.

Through the API, with the same roles:

| Route | |
|---|---|
| `POST /api/kb/{repo}/import` | multipart `files` (md or zip), `code_repo`, `replace` |
| `POST /api/kb/{repo}/import-repo` | `{"prefix": "docs/kb", "code_repo": "", "follow": true}` |
| `POST /api/kb/{repo}/check` | check objects and staleness again |
| `POST /api/kb/{repo}/review` | `{"path": "kb/…", "sha": "<kb.sha>", "verified": true}`; editor or higher, signed in; `409` when the card changed |
| `DELETE /api/kb/{repo}` | remove every imported card (generated notes stay) |
| `GET /api/kb/{repo}` | the notes, filtered by `type`, `status`, `domain`, `author`, `lang`, `object`, `tag`, `where=key=value …`, `cards_only` |
| `GET /api/kb/{repo}/note?path=` | one note: front matter, objects, staleness, links and back-links |
| `GET /api/kb/{repo}/graph` | every note and link |
| `GET /api/kb/{repo}/changes?since=7d` | the change log |

## Reading

- **Web.** The documentation list shows each card's status. The filters take
  type, status, a 1C object and any front-matter key (`where`). An open card
  shows its front matter, its objects (a missing one is marked), its staleness,
  and its links in and out. **Links** draws the graph and **Changes** lists
  what moved.
- **Search and Q&A** see cards like any note. The embedded text carries the
  title, type, status and objects, so a question about `Документ.ЗаказКлиента`
  finds the cards that name it.
  A long note is indexed in chunks: the first point is the note's start, the
  rest of the text follows in windows of about 4500 characters (up to 12 points
  per note, about 55,000 characters). Every chunk carries the note's whole front
  matter, so a filter on `status`, `domain`, `tag` or any front matter key
  matches the tail of a document too, and a note is returned once, scored by
  its best chunk. Notes indexed before this change keep working as one point;
  **Re-embed** (the re-index job, or `analyzer reindex-qdrant`) rebuilds them
  in chunks. Long notes cost more embedding calls when re-embedded.
- **MCP**: the `docs` tool of the developer profile (see
  [MCP_DEV.md](MCP_DEV.md#documentation-and-cards-docs)).

## Links

A link is any of these:

- an entry in `related`;
- a markdown link to another `.md` (`[text](../ship.md)`);
- a wiki link (`[[proc-order-ship]]` or `[[proc-order-ship|text]]`);
- an entry in `replaces`;
- for generated notes, their cross-references, and for a module note the
  modules that call it (shown as `called-by`).

A link resolves by id, by relative path, by path under `kb/`, by file name, or
by title. A link that resolves to nothing is listed as dangling, on the card
and under the graph.

A card in a knowledge-base repository can point at a note of the code
repository it is bound to. In `replaces` and `related`, write a plain path
(`processes/reserve`): Celmis looks in the card's own repository first, then in
the code repository. Write `<repo>:<path>` (`orders:processes/reserve.md`) to
name the repository. Only repositories of the same workspace that the reader
may read count. Anything else is as good as absent. The graph draws such a note
as a dashed external node, and the code repository's note lists the cards that
point at it.

## Processes from your own list

A team that documents a legacy system can hand Celmis its own list of
processes. Each process has a name, a description and starting objects. For a 1C
repository the objects are 1C objects in any spelling (`Document.Order`,
`Документ.Заказ`, `Documents.Order`). For any other repository they are code
symbols or paths. Celmis writes ONE note per process, built from the call graph
around those objects: what reads and writes them, the code that does it, and
the other processes sharing an object.

Open **Documentation**, then **Processes**, to edit the list, import it as
`.json`, `.yaml` or `.csv`, and generate all or selected processes with the
engine and language you choose. The same is available through
`GET/PUT /api/kb/{repo}/processes`, `POST .../processes/upload`,
`POST .../processes/generate` and `DELETE .../processes/{id}`. Members may
write, anyone who can read the repository may read. A list holds up to 200
processes, a name up to 200 characters, a description up to 4000 and up to 50
objects per process. A refused list names the offending row.

```yaml
processes:
  - name: Reserve goods for an order
    description: Stock is reserved when the order is confirmed.
    objects: [Document.Order, AccumulationRegister.Reserve]
```

The note is `processes/<id>.md` in the code repository's documentation, type
`process`, shaped like a draft card. It is never a verified card: its status
is `draft`, and it reads `needs-review` once the code it covers changes. It
appears in the catalog, in `docs`, in reverse lookups by object, and its change
log entries say `generate`. A push re-embeds the note but spends no model call.
Regenerate it (engine given) to redo it from the list. A verified card of a
knowledge-base repository that `replaces` the note hides it from the MCP `docs`
tool.

## The change log

Every created, changed or removed note is logged in the repository's
documentation folder. This covers generated notes as well as cards, and cards
that become stale or fresh again. The log is newest first with one entry per
note. Read it on the **Changes** tab, through `GET /api/kb/{repo}/changes`, or
with `docs changed_since=7d`. A removed generated note is listed only when the
caller may see the source path it documented.

## Not included

- **Limits and search inside knowledge packs.** Packs (`skills`, `brief`) are a
  separate feature, and these cards are not packs.
