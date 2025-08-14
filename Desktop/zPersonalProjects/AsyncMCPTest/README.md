# Claude Async MCP Server

A minimal asynchronous Model Context Protocol (MCP) server that processes Claude CLI requests concurrently. Submit multiple queries and let them process in parallel while you continue working.

## Features

- **Concurrent Processing**: Submit multiple Claude queries that run in parallel
- **Non-blocking**: Continue working while queries process in the background
- **Simple Interface**: Just three MCP tools: submit, check status, and list tasks
- **Persistent Output**: All responses saved to markdown files for future reference

## Installation

```bash
# Clone the repository
git clone https://github.com/WarrenZhu050413/claude-async-mcp.git
cd claude-async-mcp

# Install dependencies
pip install -r requirements.txt
```

## Usage

### 1. Start the Server

```bash
# Default output to ./async directory
python async_server.py

# Or specify custom output directory
python async_server.py --output-dir ~/my-async-responses
```

### 2. Configure Claude to Use the Server

Add to your Claude settings (`~/.claude/settings.json`):

```json
{
  "mcpServers": {
    "async-processor": {
      "command": "python",
      "args": ["/path/to/claude-async-mcp/async_server.py"],
      "env": {}
    }
  }
}
```

### 3. Use in Claude

Once configured, you can use these MCP tools in Claude:

```python
# Submit a query for async processing
async_submit("Explain quantum computing", model="sonnet")

# Check status of a task
async_status("task-id-here")

# List all tasks
list_tasks()
```

## How It Works

1. **Submit**: When you submit a query, it immediately returns a task ID and starts processing in the background
2. **Monitor**: A non-blocking monitor loop checks process status without blocking other operations
3. **Save**: Completed responses are automatically saved to markdown files in the output directory
4. **Continue**: You can submit multiple queries and continue working while they process

## Output Format

Each completed task creates a markdown file with:
- Query and model used
- Timestamp and duration
- Full Claude response
- Error output (if any)
- Execution details

Example: `12abc345_explain_quantum_computing.md`

## Requirements

- Python 3.7+
- Claude CLI installed and configured
- FastMCP library

## License

MIT License - See LICENSE file for details

## Contributing

Issues and pull requests welcome at [GitHub](https://github.com/WarrenZhu050413/claude-async-mcp)