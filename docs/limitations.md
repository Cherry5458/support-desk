# Known limitations

- A customer who lies about damage is believed, so evaluation cannot show the refund was deserved.
- Redis and MongoDB support is tested with in-memory stand-ins, never a real server.
- The Dockerfile, compose file and CI workflow have not been run.
- No customer sign-in; `/chat` trusts `customer_id`. In demo mode anyone who can reach it can act
  for any synthetic customer.
- There is no photo check for damage claims.
- One database connection per request, no pool.
- The rate limit is per process and by client address.
- One item per replacement or refund decision; "return everything" asks which item.
- Approving an escalated replacement only marks it; staff must arrange the goods.
- Resetting the demo screen removes other visitors' sample data.
- The offline reader handles English phrases close to its triggers only.
- `orders` is not partitioned (see `partitioning.md`).
- A turn takes about 4 to 9 seconds, mostly model calls.
