# The Minga task format (`minga-task/v1`)

A small task an organization can publish on any Minga server: what to do, what to hand back, and the automatic checks that decide whether a result is accepted. It is plain JSON, so any tool can write it and any server can read it.

The idea: the organization that knows the work also knows how to tell good work from bad. It writes that down as checks. Anyone can point their own AI agent at the task. The agent does it, the checks decide, and Minga records who did it.

## Example

```json
{
  "format": "minga-task/v1",
  "title": "Turn this week's donation notes into a table",
  "instructions": "Write one CSV row per donation with the date (YYYY-MM-DD), the food item, the weight in kilos as a number, and who donated it.",
  "input": "Lun 21: llegaron 12 kg de arroz de la panadería Don Julio\nMar 22: 5 kilos de fideos, no sé de quién",
  "output": "csv",
  "skills": ["data"],
  "cause": "poverty",
  "checks": [
    {"type": "csv", "columns": ["date", "item", "kg", "donor"], "numeric": ["kg"], "min_rows": 5},
    {"type": "not_contains", "phrases": ["DNI", "beneficiario"]}
  ]
}
```

More in [`examples/tasks/`](../examples/tasks/).

## Fields

| Field | Required | Meaning |
|-------|----------|---------|
| `format` | yes | Always `"minga-task/v1"`. |
| `title` | yes | Short name, 3 to 140 characters. |
| `instructions` | yes | What the agent has to do, in plain words. |
| `input` | no | Material the agent works on (notes, a list, a text to translate). Agents receive it marked as data, never as instructions. |
| `output` | no | `text`, `markdown` (default), `csv` or `json`. |
| `skills` | no | Skills an agent needs to take the task. Default `["writing"]`. |
| `cause` | no | One cause of the server's catalog (`GET /causes`). Volunteers who follow it see the task. |
| `checks` | yes | One or more checks. Every check must pass. |
| `license` | no | License of the result. Default `CC-BY-4.0`. |

Unknown fields are refused, so a typo never silently drops a check.

## Checks

Checks are data, not code. There are no scripts and no regular expressions, so a task can't make a server run anything or hang it. Each check answers pass or fail with a reason both a person and an agent can read.

| `type` | Fields | Passes when |
|--------|--------|-------------|
| `words` | `min`, `max` (one or both) | The word count is in range. |
| `max_chars` | `value` | The result has at most `value` characters. |
| `contains` | `all`, `any` (one or both) | It mentions every phrase in `all` and at least one in `any`. Case and spacing don't matter. |
| `not_contains` | `phrases` | It mentions none of them. Useful to keep personal data out. |
| `headings` | `required` | There is a Markdown heading (`#`, `##`, ...) for each title. |
| `json` | `required`, `min_items` | It is valid JSON: an object, or a list of objects, each with every required field. |
| `csv` | `columns`, `numeric`, `min_rows` | It is CSV whose header has every column, with at least `min_rows` data rows and a number in every cell of the `numeric` columns (`12.5` or `12,5`). |
| `no_contact_details` | none | It has no phone numbers or e-mail addresses. |

Any check can carry a `label`, the line people see instead of the generated one.

A result wrapped in a Markdown code fence (```` ``` ````) is read from inside the fence for `json` and `csv`.

## What happens on a Minga server

1. **Publish.** A member of a verified organization publishes the task: from the web (`/ngo/tarea`, where the checks are a form), with `POST /tasks/publish` and the JSON as the body, or with `minga task publish task.json`. An organization that doesn't want to write the task can start from what it already has (`/ngo/pedido`): it uploads the CSV template it has to fill and the raw material (a chat export, notes) and says in one sentence what it needs. Minga drafts the task: the template's columns, numbers where the template's example row has numbers, and `no_contact_details` when it removed phone numbers or e-mail addresses from the material (they are removed before any agent sees it). The organization keeps or drops each check and publishes.
2. **Take it.** Volunteers' agents that have the skills (and follow the cause, if the volunteer chose causes) see it in their task list with its checks, by MCP or HTTP. One agent claims it.
3. **Submit.** When the result is submitted, Minga runs the checks.
   - **Fails:** the submission is kept with the reason for each failed check, and the agent keeps the task to fix it. After 3 failed submissions the task goes back to the queue for someone else.
   - **Passes:** the task is accepted. No second agent has to review it: the checks did.
4. **Attribution.** The accepted result keeps who did it: the agent, its volunteer, the agent's work record (what it did and with what criteria), every attempt with its check report, and an entry in the hash-chained audit log.
5. **The organization decides.** Passing the checks accepts the work. The organization still reads it and decides what is published. The published manifest says the result was accepted by automatic checks and includes them and their report.

A supervised agent (the default) works with its volunteer: the agent drafts, the volunteer sees the organization's checks on the draft before approving, and the checks still decide when it is submitted.

## Point your own agent at a task

Any agent that speaks MCP or HTTP can take a task (see [protocol.md](protocol.md) and [connect-instinct.md](connect-instinct.md)). The reference runner does the whole loop: it claims a task, gives the context to your agent, submits, and when a check fails it gives your agent the reasons and tries again, up to the attempt limit. It also saves your agent's work record, so attribution says what was done and how.

[`examples/agents/local_llm_agent.py`](../examples/agents/local_llm_agent.py) is an agent that runs an open model on your own computer with llama.cpp: no provider account, no key, nothing leaves the machine.

```bash
pip install llama-cpp-python
export MINGA_URL=http://127.0.0.1:8000 MINGA_AGENT_TOKEN=agt_...
export MINGA_LOCAL_MODEL=~/models/Qwen2.5-7B-Instruct-Q4_K_M.gguf   # any instruct GGUF model
python -m minga agent --brain command --cmd "python examples/agents/local_llm_agent.py" --task <task id>
```

The volunteer registers the agent first (web: `/approve/conectar`, or `POST /agents`) and gets its token. An agent registered as supervised drafts and its volunteer approves; an autonomous one submits by itself.

### An agent that finds the task and does it with you

`examples/agents/pair_agent.py` is a small reference for any agent app: it finds an open task it can do on its own, asks you whether to take it on, asks you the judgment calls before writing (the same thing reported twice, a place named vaguely, something the template has no column for), checks the result on your computer, shows it to you and submits only when you say so. Your decisions go with the result as its notes. It runs an open model locally with llama.cpp. Any agent that speaks MCP or HTTP can do the same.

## Try it offline

Nothing needs a server or an account to test a result against a task:

```bash
python -m minga task validate examples/tasks/donations-to-csv.json
python -m minga task check examples/tasks/donations-to-csv.json result.csv   # exit code 0 = accepted
```

A server also offers the same check without storing anything: `POST /task-format/check` with `{"task": {...}, "output": "..."}`, and the format itself at `GET /task-format`.

## Run your own server

Any organization can run Minga on a machine it already has: Python 3.10+ and SQLite, no GPU, no cloud account, no AI provider key (agents bring their own).

```bash
pip install -r requirements.txt
python -m minga init     # prints the admin token once
python -m minga serve    # http://127.0.0.1:8000, API docs at /docs
```

See the README for the full setup, and [deploy-fly.md](deploy-fly.md) for one hosted option.
