# Use of AI

The code was written by AI systems, not by hand.

SAD-IDT Laboratory was developed jointly by a human and four AI systems: ChatGPT, Claude, Claude Code and Codex.

| Who | Role |
|---|---|
| **Aleksei Sadovnikov**, human, author | **Source of the idea, chief controller and orchestrator.** Set the goals, divided the work between the AI systems, had them check each other, approved or rejected each stage, ran the qualified installation, decided what is published. Education: law. Responsible for the publication. |
| **ChatGPT** (OpenAI) | Technical design and task specifications |
| **Codex** (OpenAI) | Main writer of the program code and tests in `idt-lab/`, including, according to the project records, version 0.4 of the first core (HP) |
| **Claude Code** (Anthropic) | The second core, `r2_reference_v3.py`, as stated in that file; read-only audits, repository and packaging work |
| **Claude** (Anthropic) | Protocols, hypotheses, reference data and scripts of the comparisons; review of results; `addon/`, `tools/` and these documents |

**What we cannot confirm.** The code does not name the author of the first core. The project records say that Codex prepared its version 0.4 from version 0.3, and that two tasks of that series assigned to Codex were in fact carried out by Claude Code. We therefore do not claim that the two cores come entirely from AI systems of different companies. They are separate implementations with different arithmetic, written from one specification.

**Consequences for the reader.** Claude wrote the comparison protocol and also evaluated its results, so that part is not independent. Checks by one AI system of another do not replace review by people. What can be checked without trusting anyone: the code, the data, the hashes, and the workflows that repeat the runs. AI-made errors that we found are listed in `RESULTS.md` and `KNOWN_LIMITATIONS.md`; others may remain.

The program itself uses no AI and no network.
