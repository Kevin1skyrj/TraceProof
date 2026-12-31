# 008: The dashboard's server keeps the tokens

**Context.** A browser that calls the API itself has to store a token where scripts can read it.

**Decision.** The Next.js server keeps the tokens in `httpOnly` cookies and forwards calls to the API.

**Consequences.** A script injected into a page cannot steal the session. Every call takes one more hop.
Requests from the browser need protection against cross-site requests, which the server does by
checking their origin. Two tabs that renew a session together would look like a stolen token, so
renewals are shared within a process. **With several web processes, use sticky sessions.**
