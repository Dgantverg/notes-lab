# NL-2: Import the pipeline core

**Type:** Factory · **Depends on:** – · **Built by:** Claude session

## Description

Copy `pipeline/` and `tests/test_pipeline.py` from the agent workshop project into `factory/`. Put everything project-specific in one file, `factory/project.py`: allowed paths, skipped folders, file types and check commands. Leave out the converter, the workshop tickets and old runs.

## Acceptance criteria

- `python3 -m factory --help` lists run, approve, feedback, reject and metrics
- The ported offline tests pass without an API key or network access
- No `converter/` paths remain. The eval stays out until NL-10, and `solo` is dropped because it edits code without an approval
- The factory refuses to run agents until NL-3, NL-4 and NL-13 are done
- The factory uses only the Python standard library at runtime
- The Builder still cannot run without a recorded human approval

## Security

**Risk:** High

- The imported code runs agents that edit files: the approval step must keep working, and a test covers it
- The repository is public: no old runs, local paths or keys are copied
