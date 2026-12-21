# Provenance

What this file records: the licence position of this repository and the origin
of the code in it. It is a statement of facts, not a claim of ownership over
anything it does not cover.

This repository begins at a single commit. Development happened before it, in
private, and that history is not published — nothing in it is required to
build, run, audit or fork what is here. Every dependency is declared, no
third-party source is vendored (four font files are, and are listed under
"Third-party code"), and the licence below applies to the whole tree except
where it says otherwise.

## Authorship

One author, working with an AI assistant. As of **v0.1.25** the published
history is **93 commits**, of which **65** carry a `Co-Authored-By` trailer
naming the model. The unpublished history before it was written the same way.
The **2** e-mail addresses in the commit metadata are two git configurations on
the author's machines, not two contributors.

There is no second maintainer. Every merge is self-merged and releases are cut
at one person's pace, which is why twenty-six of them landed in six days. A
reader evaluating this project should weigh that directly rather than infer it
from the shape of the log.

The numbers above are pinned to a tag rather than left as a description, so
they can be recomputed instead of taken on trust:

```bash
git rev-list v0.1.25 --count
git log --format='%b' v0.1.25 | grep -ci 'co-authored-by:.*claude'
git log --format='%ae' v0.1.25 | sort -u | wc -l
```

## Rights — AGPL-3.0, with one exception

This repository is licensed under the **GNU Affero General Public License
v3.0** — see [`LICENSE`](LICENSE) for the full text.

One exception, drawn by path so that git shows it and no separate registry of
covered files can drift out of date:

> Anything under `ee/`, and any file whose name contains `.ee.`, is covered by
> [`LICENSE_EE`](LICENSE_EE) instead.

`ee/` holds no product code. The boundary was drawn before it was needed
because adding it after the first outside contribution means re-asking every
contributor who has already sent work under an unqualified AGPL — a
contribution arrives under the licence it was made under, and no later file
changes that retroactively.

Everything shipped at the first public release is AGPL, including the parts
that look commercial: the audit console, usage and spend, compliance checks,
installation metrics. Withholding those would cost a self-hosting team — the
audience this licence is chosen for — and earn nothing while there is no key
to sell. Security controls are never enterprise-only: the audit *log* is
written by `src/security/audit.py` under AGPL and always will be.

**§13 binds here.** Celmis is used through a browser, so everyone interacting
with a running instance over a network is entitled to its source. The
application states its version and links to the source **at that version** in
its own footer — not to the default branch, which is code nobody is running.

External contributions are accepted under the AGPL; see
[`CONTRIBUTING.md`](CONTRIBUTING.md).

## Third-party code

Dependencies are declared in `pyproject.toml` and `web/package.json` and carry
their own licences. No third-party source has been vendored into this tree.

Four font files are, in `web/app/fonts/`, so that building or running an
instance asks no other host for a typeface. They are not covered by the AGPL:
each is under the **SIL Open Font License 1.1**, and the licence text with the
copyright notice is next to the files.

| File | What it is | From |
|---|---|---|
| `Archivo-Variable.woff2` | Archivo 2.001, upright, cut down (see below) | `ofl/archivo/Archivo[wdth,wght].ttf` in `github.com/google/fonts`, sha256 `0e094a7d3c7c4c25cf1310c4b30014f1dae9332220b1c2c88f4fa996f0b05053`; upstream `github.com/googlefonts/Archivo` at `b5d6398` |
| `IBMPlexMono-Regular.woff2`, `-Medium.woff2`, `-SemiBold.woff2` | IBM Plex Mono 2.005, unmodified | `fonts/complete/woff2/` of the npm package `@ibm/plex-mono` 2.5.0, published by IBM |
| `Archivo-OFL.txt`, `IBMPlexMono-OFL.txt` | the licence texts | `OFL.txt` beside the Archivo source; `LICENSE.txt` of the IBM package |

The Archivo file is a Modified Version in the licence's sense: the weight axis
is limited to 400–700 and the width axis to 75–125, and the Vietnamese block
(U+1EA0–1EF1) and three private-use code points are removed. Archivo declares
no Reserved Font Name, so the result may keep the name. It was made with
fontTools:

```bash
fonttools varLib.instancer 'Archivo[wdth,wght].ttf' wght=400:700 wdth=75:125 -o Archivo-limited.ttf
pyftsubset Archivo-limited.ttf --unicodes-file=keep.txt --layout-features='*' \
    --flavor=woff2 --output-file=Archivo-Variable.woff2
```

where `keep.txt` is every code point of the source except the ones named
above. IBM Plex reserves the name "Plex", which a modified copy may not carry,
so those three files are the ones IBM publishes, byte for byte.
