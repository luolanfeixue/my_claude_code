---
name: mcp-builder
description: Step-by-step guide for building an MCP server
---

# MCP Server Builder

Use this skill when the user asks to build, debug, or extend a Model Context Protocol (MCP) server.

## Step 1: Define the tool surface
List every tool the server will expose. For each tool write down:
- `name` (verb_noun form, e.g. `read_file`)
- `description` (1 sentence, focused on **when** to use it)
- `input_schema` (JSON Schema with `required` fields)

## Step 2: Pick a transport
- `stdio` for local single-process clients (Claude Desktop, IDE plugins)
- `http` (streamable) for shared/remote services

## Step 3: Implement handlers
For each tool:
1. Validate input (use the schema; reject unknown fields)
2. Perform the action
3. Return either `{content: [{type: "text", text: "..."}]}` or `{isError: true}` on failure

## Step 4: Register resources (optional)
If the server should expose static data (templates, docs), add `resources/list` and `resources/read` handlers.

## Step 5: Test
- Use the `mcp-cli` tool to call each tool by hand
- Verify error paths return `isError: true` (not crashes)
- Verify the server survives malformed JSON-RPC requests gracefully
