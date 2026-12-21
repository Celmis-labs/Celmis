### Changed

- **Review runs are a filterable table, and each run opens on its own page.** The list at /reviews
  filters by repository, state and verdict, and keeps the filters in the URL. A run opens to
  Summary, Findings and Changes tabs, with a side rail of details. The new diff viewer replaces the
  hand-drawn panel: it has a file list, line numbers, marks coloured by severity on the lines with
  findings, and loading, error and empty states. A finding's card shows only its own file's lines,
  and a failed background refresh no longer replaces a loaded run with an error. Old
  /reviews?run=<id> links still open the run. The webhook setup and the auto-review switch stay
  where they are for now.
