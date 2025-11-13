# large-tool-finder

Find large software and CLI tools by size so you can safely reclaim disk space. It scans common locations (PATH bins and platform-specific app directories) and reports the largest items.

## Quick start

Run via Python module (no install):

```bash
python -m large_tool_finder --help
```

After installing (editable or wheel), use the console script:

```bash
large-tool-finder --help
```

## Usage

Examples:

- Show top 50 items ≥ 50 MB (default):

```bash
large-tool-finder
```

- Show top 20 items ≥ 200 MB in JSON:

```bash
large-tool-finder --top 20 --min-size 200M --json
```

- Include extra paths (e.g., custom tool bins):

```bash
large-tool-finder --include "$HOME/custom/bin" --include /opt/tools
```

Note: Deleting system-managed tools can break other software. This CLI is non-destructive and prints suggestions only.
