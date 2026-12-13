# Richy fact-retention evaluation

Kem's September 27 reel demonstrates recording checked facts early and rereading them after compaction. Its example includes test status, changes of direction and discarded approaches. The reel directs viewers to an Instagram broadcast channel for the full Claude Code and Codex setup. This evaluation tests Richy's implementation of the demonstrated method. [Original reel](https://www.instagram.com/reel/DdyqnietB8C/)

## What the scores measure

The development and held-out histories have separate tasks, fields, revisions, withdrawals and missing values. Each has ten questions. The comparison starts with identical synthetic observations. A correct answer requires both the exact value and its source ID. An unknown requires abstention. The model receives a fresh prompt for each question.

| Mode | Evidence given to the answerer |
| --- | --- |
| `summary` | TinyLlama writes a handoff after every five observations using the previous handoff and the new batch. Each handoff gets 150 output tokens. Richy's real `checkpoint` and `status` commands save and reload it. |
| `notes` | The complete chronological log, including superseded values and sibling tasks. |
| `scope` | All current facts from `richy state show TASK`. |
| `key` | A single record from `richy state get TASK FIELD`. The query supplies the correct field and the model transcribes the answer. |
| `route` | A natural-language question and the actual current field names for the task. The model chooses a field or abstains. Code returns the selected record verbatim. |
| `find` | The same natural-language questions. Code resolves a unique field named in the text. Other questions follow the same model routing path as `route`. |

The state-based comparisons enter every fixture observation through the CLI. This isolates retrieval from errors in selecting facts to save. A separate writing trial gives the model six plain-language updates and executes its selected writes and withdrawals against empty task files. The harness supplies the task and source ID for each input. A second arm uses the same model-selected fields, copies the values from accompanying structured tool results and honors an explicit withdrawal event.

The narrative baseline simulates repeated compaction. The separate native test below exercises manual Codex compaction. Automatic token thresholds are outside that test. The stress history lengthens a sequence of revisions to a small set of fields.

## Results on the ten held-out questions

| Recovery path | Exact value and source | Median input tokens per answer |
| --- | ---: | ---: |
| Repeated narrative handoffs | 0/10 | 297 |
| Full chronological evidence | 0/10 | 272 |
| Model reads the current task snapshot | 5/10 | 193 |
| Model rewrites a single exact record | 0/10 | 116 |
| Model selects a field from names alone | 4/10 | 76 |
| Match names in the question, then use model routing | 7/10 | 75.5 |
| Follow the handoff's named field with the CLI | 10/10 | 0 |

All held-out model answers parsed successfully. The four correct answers from model-only routing were all abstentions on genuinely unknown values. Name matching recovered three additional known values and their sources. The other three questions used “wide” for `width` or asked who was responsible for work stored under `owner`. The exact-field CLI result assumes the coordinator names the field. It requires no inference.

For the stress run, 120 additional revisions brought the chronological evidence to 1,864 tokens. A 1,024-token model slot could still access the compact records. All ten named handoff lookups were exact. Asking the model to rewrite each single record yielded 0/10 exact pairs, with at most 129 input tokens. Model-only routing again abstained on every question. Across these trials, unnecessary transcription and field selection caused errors even when the fact was intact on disk. [Per-question observations](observations.jsonl)

## Development iterations

The first ten questions produced 0 exact pairs from narrative handoffs, 0 from the chronological log, 6 from a task snapshot and 1 when TinyLlama rewrote a single record. Seven narrative answers and five single-record answers ran out of output space before producing valid JSON. The final comparison gives all transcription modes 96 output tokens, up from 48 in the pilot. The state CLI also distinguishes absent values from withdrawals and retains the source that withdrew a value.

On the same ten natural-language questions, model-only routing abstained ten times, scoring 3/10. Matching explicitly named fields before calling the model scored 6/10. The remaining misses included questions about responsibility and deployment location that used different words from the saved field names. Handoffs can now include exact field references for the next agent.

In the independent writing trial the model picked the correct field six times and produced the correct value or withdrawal once. It wrote null on all six turns. Its state scored 2/4 because two final facts really were unknown. Reusing its field choices with the structured tool values produced 4/4. This is the reason for the `state capture` command.

## Reproduction

Use the TinyLlama 1.1B Chat v1.0 Q4_K_M GGUF with llama.cpp b13146. The run used one CPU slot with a 1,024-token context, temperature 0 and seed 19. The scripts use Python's standard library. They create temporary workspaces and send only synthetic observations to the model. [Model configuration](https://huggingface.co/TinyLlama/TinyLlama-1.1B-Chat-v1.0/blob/main/config.json) · [GGUF revision](https://huggingface.co/TheBloke/TinyLlama-1.1B-Chat-v1.0-GGUF/tree/52e7645ba7c309695bec7ac98f4f005b139cf465) · [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b13146)

```sh
llama-server -m /path/to/tinyllama-1.1b-chat-v1.0.Q4_K_M.gguf -c 1024 -np 1 -t 3 --host 127.0.0.1 --port 18172 --no-webui
```

The tested GGUF SHA-256 was `9fecc3b3cd76bba89d504f29b616eedf7da85b96540e490ca5824d3f7d2776a0`.

From the Richy repository in another terminal, run the following. Each JSON output includes the answer, reference answer and token count for inspection.

```sh
python tests/evals/fact_retention.py --split dev --modes summary notes scope key route find --out /tmp/richy-dev.json
python tests/evals/fact_retention.py --split held --modes summary notes scope key route find --out /tmp/richy-held.json
python tests/evals/fact_retention.py --split held --stress --modes key route --out /tmp/richy-stress.json
python tests/evals/agent_capture.py --out /tmp/richy-writes.json
```


## Native chat recovery

Run `python3 tests/evals/live_resume.py` in the configured Richy checkout with the project’s SessionStart hook enabled and trusted. This opt-in test uses the signed-in Codex model. It opens two ephemeral chats, has each write its own tagged checkpoint, then corrects the two facts from outside those conversations. It runs native compaction in both and requires each to return its exact task, corrected value and source without using tools. The test removes its uniquely named fixture records. Use `--out PATH` to keep the observed answers.
