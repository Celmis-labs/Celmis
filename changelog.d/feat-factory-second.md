### Changed

- **A Software Factory trial pauses while the server's clock is set back.** When the clock is
  more than a day behind a time the installation has already seen, every factory action and the
  factory's own background work stop, and the Factory page says the trial is paused and why.
  History stays readable, nothing of the trial is used up, and the factory comes back on its own
  once the clock is right again. A paid factory licence is not affected.

### Tests

- A clock set back more than a day pauses the factory trial on every factory route and in the
  pipeline's own check; a corrected clock turns it back on; a paid key is never asked.
