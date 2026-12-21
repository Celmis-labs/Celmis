### Changed

- **Models and providers is now one page with four tabs.** Providers are rows with a key dialog, and
  saved keys show only 'Saved · ends in xxxx' with Replace and Remove. Prices are edited inline with
  a single Save bar. The model Catalogue is a searchable table. Links from review runs to the review
  agents and fallback settings still open Model choices. Every API call and every per-workspace key
  rule is unchanged.
- **Review settings is one page with one Save, and it says what you changed from the default.** Pick
  the workspace or a repository in the header, move between sections in the list beside the form,
  and save everything from the bar that appears when something changes. Under a field you changed
  you see the note "Changed from the built-in default: Off" with a Reset link; fields still at their
  default show nothing. A save that is blocked by an invalid value tells you why. The Delivery data
  sources are now a section here, and the hydration warning on this page is fixed.

### Fixed

- **"Show me" and the guided tour find the review model controls in their new place.** Asking the
  agent where the base reasoning level, its Test button, Apply to all agents, the review model or
  the per-agent list are now opens Review settings › Models and highlights them there, instead of
  opening Models and providers, where they no longer are. The Chat, Agent and embeddings cards open
  on the Model choices tab, and the agent can also open the Models and Delivery sections of Review
  settings.
- **The agent's answers say where the review models are now.** Asked about the review model, its
  fallback, the base reasoning or one agent's model, the agent answers Review settings › Models,
  not Models and providers, and it knows the Models and Delivery sections of Review settings. A
  repository setting that tries to give the compliance agent a model of its own is refused with a
  link to Review settings › Models instead of to Models and providers.
