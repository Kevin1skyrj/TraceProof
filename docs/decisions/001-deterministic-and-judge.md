# 001: Rules first, judges second

**Context.** Rules are free, repeatable and narrow. LLM judges can grade open answers, and are slow,
costly and sometimes wrong.

**Decision.** Use a rule wherever one can decide, such as for ids, tools, numbers, JSON and refusals.
Use a judge for the rest, and never gate on a judge alone. A script measures a judge against
labels before anyone relies on it.

**Consequences.** Cases need structured expectations, which take work to write. In return most of a CI
run costs nothing and gives the same answer twice. In our calibration the offline judge agreed with
itself every time and with the labels 62% of the time, which shows that consistency is no evidence.

**Revisit when** a hosted judge has been calibrated on labels from several people.
