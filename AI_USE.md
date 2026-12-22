# Use of AI

The code was written by AI systems, not by hand.

SAD-IDT Laboratory was developed jointly by a human and four AI systems: ChatGPT, Claude, Claude Code and Codex.

| Who | Role |
|---|---|
| **Aleksei Sadovnikov**, human, author | **Source of the idea, chief controller and orchestrator.** Set the goals, divided the work between the AI systems, had them check each other, approved or rejected each stage, ran the qualified installation, decided what is published. Education: law. Responsible for the publication. |
| **ChatGPT** (OpenAI) | Technical design and task specifications |
| **Codex** (OpenAI) | Program code and tests in `idt-lab/`, including the first core (HP), except the file below |
| **Claude Code** (Anthropic) | The second core, `r2_reference_v3.py`, as stated in that file; read-only audits, repository and packaging work |
| **Claude** (Anthropic) | Protocols, hypotheses, reference data and scripts of the comparisons; review of results; `addon/`, `tools/` and these documents |

The two numerical cores were thus written by AI systems of different companies, but from one specification.

**Consequences for the reader.** Claude wrote the comparison protocol and also evaluated its results, so that part is not independent. Checks by one AI system of another do not replace review by people. What can be checked without trusting anyone: the code, the data, the hashes, and the workflows that repeat the runs. AI-made errors that we found are listed in `RESULTS.md` and `KNOWN_LIMITATIONS.md`; others may remain.

The program itself uses no AI and no network.
