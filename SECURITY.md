# Security

## Reporting a vulnerability

Report it privately through the repository's Security tab, with "Report a vulnerability". Do not describe it in a public issue. You should hear back within a week.

If you found a bug in someone else's contract with reentrix, report it to that project, not here.

## What counts

reentrix runs on code its user may not trust. Reports that matter most:

- A project that makes a scan write outside its temporary copy and the report folder, or run commands when `ffi` is off.
- A node URL, a key or another secret that ends up in the report or in the output.
- A proof that `verify` calls `confirmed`, or a fix it says `holds`, when that is false.
- Text in a repository that makes the review skill follow instructions.
- `setup` or `rules` downloading something other than what they show.

Building and testing a project runs its code. That is expected, and the README says to use a container for code you do not trust.

A check that misses a bug is not a vulnerability. Use the "Wrong or missing finding" issue form.

## Supported versions

Only the latest version on `main` gets fixes.
