# Security

TraceProof stores prompts and answers, which are often private, and it holds provider keys that cost
money. This page says how both are protected and what is not covered.

## Who can do what

| Role | Can |
|---|---|
| Viewer | Read everything in the workspace |
| Member | Send traces, create datasets, prompts and experiments, give feedback |
| Admin | Manage projects, API keys, members, prices and limits, and read the audit log |
| Owner | Everything, including other owners. The last owner cannot be removed |
| API key | What a member can do, in one project only |

**Between workspaces nothing is shared.** One function guards all project data and answers 404 for what a
caller may not see. Behind it, composite foreign keys make PostgreSQL refuse links between projects.
Tests try every kind of id as a stranger.

## Credentials

- Passwords are hashed with Argon2. API keys and refresh tokens are stored as hashes and shown once.
- Access tokens last 15 minutes. A refresh token works once, and using it twice ends the session.
- The browser never holds a token that scripts can read. Writes from other sites are refused.
- Provider keys come only from the environment of the worker. They are never stored in the database,
  returned by the API or logged. Users cannot choose the address that a key is sent to.

## Untrusted input

| Input | Protection |
|---|---|
| Answers and documents under evaluation | Sent to a judge as JSON and declared untrusted; the reply must match a schema |
| Patterns in evaluators | RE2, which takes linear time for every pattern |
| JSON schemas | Checked in a separate process without secrets, stopped after 3 seconds. Remote references are not fetched |
| Prompt templates | Only `{{name}}` is replaced. There is no logic to exploit |
| Reports | Text is escaped in HTML, Markdown and JUnit |
| Imports | Size limits, strict fields, `yaml.safe_load`, no archives |
| Requests | 10 MB and rate limits per user, key and address |

## Private data

The SDK removes values with telling names such as `password` before sending; it does not search free text.
Each workspace chooses how long traces are kept. Logs, metrics and TraceProof's own telemetry contain
routes and ids, not content. Important changes go to an audit log.

## Before others can reach your server

1. Set `TRACEPROOF_ALLOW_REGISTRATION=false` once everyone has an account. Registration is open by default,
   because Compose listens on this machine only.
2. **Provider keys cost money.** With open registration, set `TRACEPROOF_PROVIDER_WORKSPACES` to the workspaces
   that may use them. Otherwise any new user can run experiments at your expense. TraceProof has no
   spending limit, so set one with the provider as well.
3. Follow the [checklist for public servers](deployment.md#a-public-server): HTTPS, `X-Forwarded-For`, metrics.

## Known limits

- **Email addresses are not verified.** Someone can register with the address of another person. Before you
  add a member, make sure that the account belongs to them.
- Registration reveals whether an address has an account.
- Many wrong passwords for one address block sign-in to it for up to a minute, also for its owner. Without
  this, guesses from many addresses would be unlimited.
- A judge can be persuaded by the text that it judges. This is harder with the measures above, not impossible.
- Traces are not encrypted by TraceProof. Encrypt the disk or use a managed database.
- There is no single sign-on, second factor or password reset.

## Review

An independent review of the code on 2026-12-31, done by an AI agent and not by a security firm, found no
access across workspaces. It found several ways for a registered user to stall the server or spend provider
money. Those were fixed, each with a test that repeats the attack. What was not fixed is listed above.

## Report a problem

Please do not open a public issue. Use *Report a vulnerability* in the repository's *Security* tab on GitHub.
