# Contributing to browserMCP

🚧 This project is a **work in progress**. Expect breaking changes, missing features, and rough edges. Contributions are welcome.

## How to contribute

1. **Check `PLAN.md`** — it lists the phased build plan and open questions. Pick an item marked `[ ]` or an open question.
2. **Create a branch** from `main`:

   ```bash
   git checkout -b feature/your-feature-name
   ```

3. **Make your changes** — keep them focused. Prefer small, reviewable PRs.
4. **Validate**:
   - JSON files parse: `python -m json.tool file.json`
   - Python compiles: `python -m py_compile mcp-tool/server.py acp-review/review_agent.py`
5. **Commit** with a clear message and open a pull request.

## Areas that need help

- Docker build verification (Docker was not available in the build environment)
- End-to-end test against a real headless Chromium container
- ACP/lean-agent reviewer endpoint wiring (`ACP_REVIEW_ENDPOINT`, `LEAN_AGENT_CMD`)
- More safety rules examples in `rules/rules.json.example`
- Real-world session capture and storage-state shape validation

## Code style

- Python: follow PEP 8 where practical
- JSON: 2-space indentation
- Keep secrets out of the repo — `sessions/storage-state.json` and `rules/rules.json` (real, non-example files) are gitignored

## License

By contributing, you agree your contributions are licensed under the MIT License.
