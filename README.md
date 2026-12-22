# hr-pii-gate

Checks an employee CSV before Claude sees it. It sorts columns into Red, Yellow and Green, blocks red, and strips the yellow you don't need.

This is the framework from [Using Claude Safely with Employee PII](https://nickdowler.com/writing/the-pii-problem/) as a tool. One Python file, standard library only, nothing leaves your machine.

| Tier | Columns | What happens |
|---|---|---|
| Red | SSN, compensation, health and benefits elections, disciplinary, visa and immigration, background checks, sexual orientation, union membership | Always removed. No flag keeps it. |
| Yellow | Employee ID, name, email, department, title, manager, start date, location | Kept only if needed. |
| Green | Benefits plan name, headcount and other aggregates | Kept. |

Two rules go beyond the header names:

- Any column containing an SSN pattern (`123-45-6789`) is red, whatever it is called.
- A column the tool doesn't recognize is treated as yellow and removed unless you ask for it by name. That includes things the article doesn't list, such as date of birth or bank account.

By default "needed" means the article's eight fields: employee ID, department, title, start date, location, benefits plan name, manager ID and employment status.

## CLI

Needs Python 3.8 or newer.

```
git clone https://github.com/ndowler/hr-pii-gate.git
cd hr-pii-gate
python hr_pii_gate.py examples/hris-export.csv
```

```
RED, blocked: annual salary, column 12 (SSN pattern in values), visa status
YELLOW, not needed: full name, work email, column 14 (unrecognized header)
YELLOW, kept: employee id, department, job title, start date, location, manager id, employment status
GREEN: benefits plan name
```

Write a safe copy, or keep only the columns you name:

```
python hr_pii_gate.py export.csv --out clean.csv
python hr_pii_gate.py export.csv --need "department,start date" --out clean.csv
```

`--need` replaces the default list. An existing output file is never overwritten. A scan without `--out` exits 0 if the file is ready to share and 1 if it isn't.

## Claude Code hook

Add this to `.claude/settings.json` in the project where you work with HR exports, with your own path to the clone. Use `python3` if that is your command.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Read|Grep|Bash|PowerShell",
        "hooks": [{ "type": "command", "command": "python \"/path/to/hr-pii-gate/hr_pii_gate.py\" --hook" }]
      }
    ],
    "UserPromptSubmit": [
      {
        "hooks": [{ "type": "command", "command": "python \"/path/to/hr-pii-gate/hr_pii_gate.py\" --hook" }]
      }
    ]
  }
}
```

When Claude tries to open a CSV with red or unneeded yellow columns, or you attach one with `@file.csv`, the hook blocks it and gives the command that makes a clean copy. To allow other yellow columns, add `--need "..."` to both hook commands. The hook's list applies even to copies made with a wider `--need`, as long as they are named `.csv`.

Test it after setup: ask Claude to read `examples/hris-export.csv`. If it can, the hook isn't running. A wrong path or Python command makes Claude Code skip the hook, not block.

Install it per project, not globally. It blocks any CSV with columns it doesn't recognize, HR or not.

## What it doesn't catch

This stops accidents. It is not a security boundary or legal advice.

- Data pasted straight into the chat, Excel files, and anything not named `.csv`.
- Commands that reach a CSV without naming it, such as `cat data/*`, a folder-wide search, `cd data && cat export.csv`, or a script that opens the file itself.
- Sensitive text inside a column you chose to keep, other than SSN patterns with dashes or spaces.
- Your Claude plan. Yellow data still needs Team or Enterprise.
- Small groups that identify people. Review the output before you share it.

## Tests

```
python -m unittest
```

## License

MIT
