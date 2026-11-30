# 0036. HTTP integrations: named endpoints with secrets as references, allowed hosts and limits

- **Status:** accepted
- **Date:** 2026-10-02

## Context

On a shop floor, the systems FloorMesh shows have APIs of their own. A test bench
can be asked for a detailed analysis while it is online. A warehouse system says
what a location holds. A switch has a status page. People want to reach them from
FloorMesh: a widget's button that asks the bench, a card that shows the location's
content, a probe that checks a device every few minutes.

Connectors bring data in, on their own schedule (ADR-0011, ADR-0032). Calls are the
other way round: FloorMesh asks, when something happens. Today a widget's action can
only set attributes or send a command through the entity's connector (ADR-0025).

A call to another system from the server is a risk of its own:

- the server holds that system's credentials, which must not leak through the API,
  the logs or a validation error;
- the server reaches hosts browsers cannot, so a call must not be steerable to any
  of them (server-side request forgery);
- a slow or chatty system must not tie up the server, and a busy screen must not
  flood the other system.

## Decision

- **Integrations are named, in the database, with revisions**, like connector
  instances (ADR-0032): `integrations (workspace, id)`, the definition as written,
  a revision for `If-Match`, every change audited. People with the new team
  permission `integrations:manage` (administrators have it) read, write and try
  them, in `/api/integrations` and the web client's Integrations page. Other
  features call them by id and check their own permissions first.
- **A definition** says:
  - `method` and `url`, with `headers` and a JSON `body` that are templates over
    the call's parameters (`{lot}`), the entity it is about
    (`{entity.attributes.host}`) and its secrets (`{secrets.token}`). The
    parameters are declared (`params`), with examples for trying; a call with an
    unknown parameter or without a required one is refused.
  - `secrets`: where to read each, `env:NAME` or `file:/run/secrets/name`, never
    the value. A literal is refused when the definition is saved, and the problem
    names the field, not the value. A reference that cannot be read refuses the
    save too.
  - `allowed_hosts`: the only hosts it may reach (a port, when only that one).
    Mandatory.
  - `timeout` (5 s by default, 30 at most) for the whole call, `max_response`
    (256 KB by default, 4 MB at most), `cache_ttl` for answers (none by default),
    `rate_limit` (calls a minute for everyone, 60 by default).
  - `results`: values taken from a JSON answer with JSONPath, as connectors'
    mappings do (RFC 9535, the first match).
- **Before a call leaves**: every value put into the URL is percent-encoded, `/`,
  `?`, `#`, `@` and `&` included, so a value cannot add a host, a path or a query;
  a placeholder of the URL without a value refuses the call; the URL's scheme is
  `http` or `https`; its host is one of `allowed_hosts`; header values have no line
  breaks; the rate limit allows one more call.
- **While it runs**: one deadline; redirects are followed by hand, at most three,
  to allowed hosts only; the answer is read up to `max_response` and the call fails
  past it.
- **What is kept**: each call goes into the integration's log (the last 200, in
  memory) and the server's log: who, when, the method, scheme, host and path (never
  the query nor the body), the outcome, the status, the duration. The secrets'
  values are taken out of what is logged. A 2xx answer is cached for `cache_ttl`,
  per integration revision and request.
- **Trying** calls the definition as written, saved or not, with sample values, and
  shows the answer (16 KB of it) besides the values: it uses no cache.
- **Uses** come in their own steps: widgets' actions (`call`, iteration 11 step
  14), cards (part C) and probes (part N).

## Alternatives considered

- **Calls from the browser.** The browser has the person's session but not the
  other system's credentials, and the other system would need CORS for every page.
  Calls from the server keep the credentials there.
- **Any host, with a list of forbidden networks** (private addresses, metadata
  endpoints). On an intranet the systems to reach are on private networks, so the
  list would forbid what is needed. Naming the hosts each integration may reach is
  simpler to read and to audit.
- **Following redirects with the HTTP client.** It would follow them to any host.
- **Integrations in a file, like connectors.** Connectors needed a file for sites
  that configure everything as code; integrations can be added to it later with the
  same take-over rules if that is asked for.
- **Keeping the calls in the database.** A call is operational, not a change: the
  server's log has them all, and the page shows the last ones.

## Consequences

- An administrator who adds an integration decides which hosts the server will
  reach for it; nobody else can widen that.
- The server's secrets for other systems stay on the server, read when a call is
  made, and never come back in an answer.
- The log of calls is lost at restart; the server's structured log keeps them.
- A system that is down costs at most `timeout` per call, and the rate limit and
  the cache keep a busy view from multiplying calls.
