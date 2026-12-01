# linkedin-send-queue: default context

Generic settings for `linkedin-send-queue`. A repository can replace any `##` section below with a section of the same heading in its `.my-local-ai/context/linkedin-send-queue.md`.

## App name

linkedinify

## Operator env file

Unset. Absolute path of an env file on this machine, used only when **Queue source** is `ssh`. When it is unset and the source is `ssh`, the skill stops and asks for the path.

## SSH alias variable

`LINKEDINIFY_SSH_ALIAS`: the variable in the operator env file that holds the SSH alias of the host running the app.

## Remote root variable

`LINKEDINIFY_REMOTE_ROOT`: the variable in the operator env file that holds the app's folder on that host.

## Queue source

`local`. Where the queue lives for this run.

- `local`: a linkedinify install on this machine (`linkedinify` on `PATH`). No SSH. This is the default.
- `ssh`: the host named by the operator env.
- `json`: a queue snapshot file the user attaches for this run. No SSH. Do not guess a path.

When the source is `json`, stop new invites when `sent_week` plus sends this run would pass `weekly_cap` from the snapshot, unless the user already said to override. Record outcomes in the sibling results file, not in the snapshot. After the run, tell the user to run `linkedinify import` on that results file on the instance that discovers for this login. Do not import it yourself.

## Queue list command

The bundled adapter, run on the host over SSH. It suits an app that keeps its leads in SQLite with the tables `scripts/queue_io.py` describes; add `--db <file>` before `list` when the database is not at the adapter's default path. An app with its own queue command replaces this section with that command.

```bash
ssh "$LINKEDINIFY_SSH_ALIAS" "cd $LINKEDINIFY_REMOTE_ROOT && .venv/bin/python - list" < "$SKILL/scripts/queue_io.py"
```

## Queue record command

The same adapter, writing outcomes back. An app with its own queue command replaces this section with that command, keeping the three outcome flags.

```bash
ssh "$LINKEDINIFY_SSH_ALIAS" "cd $LINKEDINIFY_REMOTE_ROOT && .venv/bin/python - apply --sent ID,ID --already ID,ID --email ID,ID" < "$SKILL/scripts/queue_io.py"
```

When **Queue source** is `local`, use these instead (no operator env):

```bash
linkedinify queue list
linkedinify queue apply --sent ID,ID --already ID,ID --email ID,ID
```

When **Queue source** is `json`, the snapshot path is the file the user attached. `RESULTS` is that path with `.json` replaced by `.results.json`.

```bash
python3 "$SKILL/scripts/queue_snapshot.py" --snapshot SNAPSHOT list
python3 "$SKILL/scripts/queue_snapshot.py" --snapshot SNAPSHOT apply --sent ID,ID --already ID,ID --email ID,ID
```
