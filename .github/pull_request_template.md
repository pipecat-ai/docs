## Summary

<!-- What does this change, and why? -->

## Which branch?

Does this describe something that hasn't been released yet? If so, change the
base branch from `main`:

| Waiting on a release of       | Base branch       |
| ----------------------------- | ----------------- |
| Pipecat                       | `next/pipecat`    |
| Pipecat Cloud                 | `next/cloud`      |
| Web client SDK or transports  | `next/client-web` |
| Nothing (already works today) | `main`            |

Community integration pages usually go to `main`, unless they need a Pipecat
feature that isn't released yet.
