### Changed

- **The sign-in form no longer says "invalid email or password" when sign-in is paused.** After
  too many failed attempts the API refuses even the right password for a while (429: an hour by
  default, longer if the operator set it, and less for the per-address rate limit); the form now
  says so under the password field, without promising a time, and tells the person to tell their
  administrator if the attempts were not theirs. A deactivated account is still answered like a wrong password, on
  purpose, so that the form does not reveal which addresses have an account.
