# 007: Hosted and local models behind one interface, offline by default

**Context.** Hosted models are better and cost money. Local ones are private and need hardware. A demo
and CI should need neither.

**Decision.** One interface with adapters for Anthropic, OpenAI-compatible servers, Gemini and Ollama, and
rule-based stand-ins as the default. Adapters use HTTPX and not the vendors' SDKs, so timeouts,
retries and errors behave the same.

**Consequences.** Everything runs without keys, and results are labelled as synthetic. New provider
features have to be added by hand. The adapters were tested against stubbed replies, never against
the live services, so the first real call may show differences.
