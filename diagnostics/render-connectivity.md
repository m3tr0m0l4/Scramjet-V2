# One-shot Render connectivity comparison

This diagnostic issues one ordinary unauthenticated HTTPS GET per fixed public
destination from the service itself, outside Scramjet and Wisp. It does not
follow redirects, retry requests, change IP selection beyond the existing
IPv4-first preference, or disable TLS verification. It logs timings, status,
selected public destination address and a bounded boolean for Reddit's network
security message, not response bodies, cookies or credentials.

On a free Render web service without shell access, temporarily use this branch
and change the Start Command from `npm start` to:

```sh
node scripts/render-connectivity.mjs --serve
```

The unchanged service starts normally and the four native probes run once per
process startup. In the Render Logs view, filter for `[network-probe]`.
Then compare a single normal navigation to the same destination in the deployed
Scramjet shell. Do not retry an explicit access denial or challenge.

Restore the previous Start Command and branch after the experiment. On an
instance with shell access, run `node scripts/render-connectivity.mjs` instead.

The native client intentionally identifies itself as a diagnostic, so different
HTTP outcomes alone cannot prove a rewriting defect or IP-based restriction.
TCP failures are observed before any HTTP headers are sent. Timings after DNS
are cumulative from request start. A missing Reddit message flag is not proof
of access: the response sample is limited to 64 KiB and not decompressed.
An HTTP 3xx is a redirect, not a successful page load. No access controls are
circumvented.

No production runtime or transport changes are included.
