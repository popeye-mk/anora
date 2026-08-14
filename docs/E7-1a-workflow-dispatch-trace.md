# E+7.1a–e — Workflow Dispatch Trace & Fix Report

**Date:** 2026-04-23  
**Test file:** [`tests/test_e7_1a_workflow_dispatch.py`](../tests/test_e7_1a_workflow_dispatch.py)  
**Status:** 10/10 tests passing

---

## Objective

Run 3 workflow queries through the dispatcher manually, capturing:
- Raw skill output
- `definitive_answer` flag behaviour
- Final response after the LLM wrapper (post-dispatch finalization)
- Whether skill output reaches the user unchanged

## Queries Tested

| # | Query |
|---|-------|
| 1 | "Add a task: buy groceries tomorrow" |
| 2 | "Remind me to call the dentist at 3pm" |
| 3 | "Take a note: meeting agenda for Friday" |

---

## Pipeline Architecture

Each query can flow through **two dispatch paths**:

```
User Input
    |
    v
[Dispatcher: handle_command()]
    |
    +---> Fast-path regex? -----> [fast_paths.py] --> finalize_response
    |
    +---> Coordinator route? ---> [WorkflowAgent.run()] --> finalize_response
    |
    +---> Skill registry match? -> [skill_fn(args, speaker)] --> finalize_response
    |
    +---> LLM intent classify --> [COMMAND/QUESTION/...] --> finalize_response
```

### Post-dispatch pipeline (`finalize_response`)

```
Raw skill/agent output
    |
    v
[1] localize_response_message()   -- static translation table lookup
    |
    v
[2] AnswerEnricher.enrich()       -- source attribution, style, Belgian context
    |
    v
[3] Dedup guard                   -- suppress identical consecutive replies
    |
    v
[4] conversation_add()            -- record in conversation history
    |
    v
[5] episodic_add()                -- fire-and-forget episodic memory log
    |
    v
Final user-facing message
```

---

## Trace Results

### Query 1: "Add a task: buy groceries tomorrow"

#### Path A: Direct Skill ([`skill_taskadd`](../skills/tasks.py:29))

| Field | Value |
|-------|-------|
| **Skill args** | `"buy groceries tomorrow"` (registry strips alias prefix) |
| **Raw output** | `"Task added: buy groceries tomorrow"` |
| **Definitive?** | Yes — direct confirmation, no LLM needed |
| **`ok` flag** | `True` |

#### Path B: WorkflowAgent ([`WorkflowAgent.execute()`](../anora_core/agents/workflow_agent.py:330))

| Field | Value |
|-------|-------|
| **`can_handle()`** | `True` — "task" keyword matches |
| **`plan()` result** | `{'task_list': True}` |
| **Raw output** | `"No pending tasks."` |
| **Definitive?** | No — **ROUTING GAP** |

> **Finding:** The phrase "Add **a** task" does not match the agent's
> `plan()` keyword `"add task"` (no article). The agent falls back to
> `task_list` instead of `task_add`. In the real dispatcher this is
> harmless because the skill registry resolves the alias `"add task"`
> first (coordinator is tried *after* fast-path but *before* LLM
> classification, and the skill registry match at line 665 of
> [`dispatcher.py`](../anora_core/runtime/dispatcher.py:665) catches it).

#### Path C: Skill → `finalize_response`

| Field | Value |
|-------|-------|
| **Raw output** | `"Task added: buy groceries tomorrow"` |
| **Final output** | `"Task added: buy groceries tomorrow"` |
| **Unchanged?** | **Yes** |

---

### Query 2: "Remind me to call the dentist at 3pm"

#### Path A: Direct Skill ([`skill_remind`](../skills/tasks.py:93))

| Field | Value |
|-------|-------|
| **Skill args** | `"to call the dentist at 3pm"` |
| **Raw output** | `"One-time reminder set for 2026-04-23 15:00: to call the dentist"` |
| **Definitive?** | Yes — [`parse_natural_reminder()`](../anora_core/workflow/task_management.py) parsed the time |
| **`ok` flag** | `True` |

#### Path B: WorkflowAgent

| Field | Value |
|-------|-------|
| **`can_handle()`** | `True` — "remind me" keyword matches |
| **`plan()` result** | `{'reminder_add': True}` |
| **Raw output** | `"Reminder creation requires structured input (time + text). Use the skill command: remind me <time> <text>."` |
| **Definitive?** | No — agent **cannot** parse natural-language time expressions |

> **Finding:** The WorkflowAgent correctly identifies the intent
> (`reminder_add`) but lacks the natural-language time parser that
> [`skill_remind`](../skills/tasks.py:93) uses via
> [`parse_natural_reminder()`](../anora_core/workflow/task_management.py).
> It returns an informational fallback instead. In the real dispatcher,
> the skill registry alias `"remind me"` resolves first, so the agent
> path is never reached for this query.

#### Path C: Skill → `finalize_response`

| Field | Value |
|-------|-------|
| **Raw output** | `"One-time reminder set for 2026-04-23 15:00: to call the dentist"` |
| **Final output** | `"One-time reminder set for 2026-04-23 15:00: to call the dentist"` |
| **Unchanged?** | **Yes** |

---

### Query 3: "Take a note: meeting agenda for Friday"

#### Path A: Direct Skill ([`skill_note`](../skills/notes.py:19))

| Field | Value |
|-------|-------|
| **Skill args** | `"meeting agenda for Friday"` (registry strips "take a note" alias) |
| **Raw output** | `"Note saved: meeting agenda for Friday"` |
| **Definitive?** | Yes — direct confirmation |
| **`ok` flag** | `True` |

#### Path B: WorkflowAgent

| Field | Value |
|-------|-------|
| **`can_handle()`** | `True` — "note" keyword matches |
| **`plan()` result** | `{'note_list': True, 'daily_brief': True}` |
| **Raw output** | `"No notes saved.\n\nGood evening! You have 0 pending tasks..."` |
| **Definitive?** | No — **ROUTING GAP** |

> **Finding:** Same pattern as Query 1. The phrase "Take **a** note"
> does not match `"add note"` / `"save note"` / `"new note"` in the
> agent's `plan()`. Falls back to `note_list` + `daily_brief`. The
> skill registry alias `"take a note"` (defined in
> [`skills/notes.py:88`](../skills/notes.py:88)) resolves first in the
> real dispatcher.

#### Path C: Skill → `finalize_response`

| Field | Value |
|-------|-------|
| **Raw output** | `"Note saved: meeting agenda for Friday"` |
| **Final output** | `"Note saved: meeting agenda for Friday"` |
| **Unchanged?** | **Yes** |

---

## Answer Enricher Isolation

The [`AnswerEnricher`](../anora_core/conversation/answer_enricher.py:76) was tested
in isolation with all 3 workflow confirmation messages:

| Input | Enriched Output | Modified? |
|-------|----------------|-----------|
| `"Task added: buy groceries tomorrow"` | Same | No |
| `"One-time reminder set for 2026-04-23 15:00: call the dentist"` | Same | No |
| `"Note saved: meeting agenda for Friday"` | Same | No |

The enricher passes workflow confirmations through unchanged because:
1. They are **not** health-domain answers (`_is_health_answer` → `False`)
2. They are **not** Belgian-topic answers (`_is_belgian_topic` → `False`)
3. They are single-sentence, short confirmations (style formatting skips them)
4. `show_answer_source` is `False` (no source attribution appended)

---

## `definitive_answer` Flag Analysis

The `definitive` concept in the enricher is checked via `ctx.get("definitive")`:

| Scenario | `definitive` set? | Effect |
|----------|-------------------|--------|
| Skill direct dispatch | Not explicitly set | Enricher runs but is a no-op for short confirmations |
| WorkflowAgent dispatch | Not explicitly set | Same — enricher is a no-op |
| Health vital logging | Could be set by caller | Would skip style formatting |

For workflow skills, the `definitive` flag is **not used** because the enricher
already short-circuits on these messages (they are short, non-health,
non-Belgian). The flag would only matter for longer LLM-generated answers
where style reformatting might apply.

---

## Summary

### Does skill output reach the user unchanged?

**Yes.** For English-language workflow confirmations, the entire
`finalize_response` pipeline acts as an **identity transform**:

1. **`localize_response_message()`** — no translation entry exists for
   dynamic messages like `"Task added: buy groceries tomorrow"`, so the
   message passes through unchanged.
2. **`AnswerEnricher.enrich()`** — all enrichment conditions
   (health template, style formatting, Belgian context, source attribution)
   evaluate to `False` for workflow confirmations.
3. **Dedup guard** — only triggers on consecutive identical replies.

### WorkflowAgent routing gaps found

| Query Pattern | Expected Plan | Actual Plan | Root Cause |
|--------------|---------------|-------------|------------|
| "Add **a** task: ..." | `task_add` | `task_list` | Article "a" breaks substring match |
| "Take **a** note: ..." | `note_add` | `note_list` | "take a note" not in keyword list |
| "Remind me to ... at 3pm" | `reminder_add` (with execution) | `reminder_add` (info only) | Agent lacks NL time parser |

These gaps are **not user-facing** because the skill registry resolves
these aliases first in the real dispatcher. However, if the coordinator
were to be promoted to primary routing (bypassing the skill registry),
these gaps would need to be addressed by:
- Adding article-tolerant patterns to `plan()` (e.g., `"add a task"`)
- Wiring `parse_natural_reminder()` into the WorkflowAgent's reminder_add path
- Adding `"take a note"` to the note_add keyword list

---

## E+7.1b/c/d — Skill Output Fixes

### E+7.1b: `skill_taskadd` (tasks)

**Status:** No change needed.

[`skill_taskadd`](../skills/tasks.py:29) already returns `"Task added: {text}"` which
matches the `"Task added:"` prefix in
[`_DEFINITIVE_ANSWER_PREFIXES`](../anora_core/prompts.py:591).
The `is_definitive_skill_answer()` function correctly identifies this as definitive.

### E+7.1c: `skill_note` (notes)

**Status:** No change needed.

[`skill_note`](../skills/notes.py:19) returns `"Note saved: {content}"` (via
`localized_text("note_saved_with_content", content=...)`) which matches the
`"Note saved:"` prefix in `_DEFINITIVE_ANSWER_PREFIXES`.

### E+7.1d: `skill_remind` (reminders)

**Status:** Fixed.

**Problem:** The underlying functions returned generic messages without
description or time:
- [`reminder_add_once()`](../anora_core/workflow/task_management.py:424) returned `"One-time reminder added."`
- [`reminder_add()`](../anora_core/workflow/task_management.py:399) returned `"Reminder added."`

Neither matched the `"Reminder set:"` prefix in `_DEFINITIVE_ANSWER_PREFIXES`.

**Fix applied:**

| File | Change |
|------|--------|
| [`task_management.py:421`](../anora_core/workflow/task_management.py:421) | `reminder_add()` now returns `"Reminder set: {text} at {HH:MM} daily"` |
| [`task_management.py:442`](../anora_core/workflow/task_management.py:442) | `reminder_add_once()` now returns `"Reminder set: {text} at {YYYY-MM-DD HH:MM}"` |
| [`prompts.py:591`](../anora_core/prompts.py:591) | Added `"Reminder added."`, `"One-time reminder added."`, `"No reminders."`, `"Removed "` to prefix list |

**New output format:**
```
Reminder set: call the dentist at 2026-04-23 15:00
Reminder set: take medicine at 08:00 daily
```

---

## E+7.1e — Ground Truth Updates

Updated [`data/eval/ground_truth.json`](../data/eval/ground_truth.json) to match
the new reminder output format:

| Entry ID | Old `ground_truth_answer` | New `ground_truth_answer` |
|----------|--------------------------|--------------------------|
| `en_workflow_003` | `"One-time reminder added."` | `"Reminder set: call the dentist at 15:00"` |
| `nl_workflow_003` | `"One-time reminder added."` | `"Reminder set: de tandarts te bellen at 15:00"` |
| `fr_workflow_003` | `"One-time reminder added."` | `"Reminder set: appeler le medecin at 14:00"` |

Task and note ground truth entries were already correct:
- `en_workflow_001`: `"Task added: buy groceries tomorrow"` -- matches actual output
- `en_workflow_004`: `"Note saved: meeting agenda for Friday"` -- matches actual output

---

## `_DEFINITIVE_ANSWER_PREFIXES` Reorganization

The prefix list in [`prompts.py`](../anora_core/prompts.py:591) was reorganized
into logical sections with comments, and the following entries were added:

| New Prefix | Matches |
|-----------|---------|
| `"Reminder added."` | Legacy daily reminder output (backward compat) |
| `"One-time reminder added."` | Legacy one-time reminder output (backward compat) |
| `"No reminders."` | Empty reminder list response |
| `"Removed "` | `"Removed N completed task(s)."` from `task_clear_done()` |

All 122 tests pass after changes (skill tests, prompt quality tests, ground truth
dataset validation, routines tests).
