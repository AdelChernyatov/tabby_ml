# OpenAI Harness

This repository does not currently contain OpenAI SDK, Agents SDK, Evals API, or
agent runtime code. In this project, "OpenAI Harness" refers to the planned
coordination and evaluation layer around Tabby ML workflows.

The harness should be introduced as an isolated layer that can run evaluations,
coordinate agent-like workflows, and record results without hiding the current
state of the core backend.

## External OpenAI Concepts

Use official OpenAI documentation as the source of truth when implementing this
layer:

- Agents SDK: https://platform.openai.com/docs/guides/agents-sdk/
- Agent evals: https://platform.openai.com/docs/guides/agent-evals
- Evals API reference: https://platform.openai.com/docs/api-reference/evals

Relevant concepts from those docs:

- Agents SDK is intended for agentic applications where a model can use tools,
  context, handoffs, streaming, and traces.
- Agent evals are intended to measure agent quality with reproducible
  evaluations.
- The Evals API manages eval definitions, runs, data sources, graders, and run
  output items.

## Harness Responsibilities

The harness should eventually coordinate:

- prompt and workflow evaluation for dataset upload, training setup, and result
  interpretation flows;
- reproducible eval datasets for representative tabular ML tasks;
- grader definitions for correctness, safety, schema adherence, and usefulness;
- run metadata, traces, and links back to application job IDs;
- comparison of model, prompt, and workflow changes before they affect product
  behavior.

The harness should not own:

- billing ledger correctness;
- model artifact storage;
- core training implementation;
- API authentication and authorization;
- database migrations.

Those belong to the product backend and should expose contracts that the harness
can call or evaluate.

## Proposed Repository Shape

Introduce harness code only when implementation begins. A conservative layout is:

```text
app/
  harness/
    __init__.py
    datasets.py
    evals.py
    graders.py
    runner.py
    schemas.py
```

Suggested responsibilities:

- `schemas.py` - typed request, dataset item, grader result, and run summary
  contracts.
- `datasets.py` - load and validate local or platform eval data.
- `graders.py` - define local grader helpers and remote grader configuration.
- `evals.py` - create or update eval definitions.
- `runner.py` - run evaluations and persist summaries.

Keep command-line entry points separate from service startup. The API and worker
should not import harness modules on startup unless the runtime dependency is
intentional and tested.

## Initial Evaluation Targets

Start with small, deterministic evals:

1. Dataset schema interpretation: given a tabular schema and target column,
   produce a valid training plan.
2. Metric explanation: given model metrics, explain the selected baseline model
   without overstating confidence.
3. Prediction request validation: identify missing or invalid feature values.
4. Billing explanation: explain estimated credit usage from structured inputs
   once billing contracts exist.

Each eval item should include structured input, expected output constraints, and
clear grader criteria.

## Required Contracts Before Implementation

Before adding harness code, define:

- where eval datasets live;
- which model IDs and parameters are allowed;
- how OpenAI credentials are supplied;
- what output schema every harness run returns;
- how traces and eval run IDs are stored;
- which CI or local command verifies the harness.

## Environment Variables

Expected future variables:

- `OPENAI_API_KEY` - OpenAI API key.
- `OPENAI_HARNESS_MODEL` - default model for harness runs.
- `OPENAI_HARNESS_EVAL_ID` - optional existing eval identifier.
- `OPENAI_HARNESS_OUTPUT_DIR` - local output directory for run summaries.

Do not add these to `.env.example` until the code consumes them.

## Implementation Checklist

When the harness is implemented, update this document with exact paths and
commands. At minimum, include:

- install instructions for the OpenAI dependency;
- the command to run a local eval;
- the command to run the same check in CI;
- example redacted output;
- failure modes and retry behavior;
- links to stored traces or eval runs when available.
