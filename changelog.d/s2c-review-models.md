### Changed

- **The review models are set in Review settings, under Models.** The review engine, model,
  fallback, base reasoning with Apply to all agents and the per-agent overrides moved there from
  Models and providers and are saved with the page's one Save. Links from Models and providers and
  the old anchors forward to the new place.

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
