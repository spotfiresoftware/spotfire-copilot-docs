# Agents and external tools

Besides its own tools, Copilot can work with specialist agents and with tools from services your organization has connected. Which agents and services are available is set by your administrator; you see only those that are available to you and currently working.

## Let Copilot propose an agent

When your request is a workflow that one of the agents is built for, Copilot does not do that work itself. Instead, it briefly says what the agent would do and shows a **Run with** button under its answer, named after the agent. Click the button to send the task to the agent, or ignore it and carry on.

## Work with an agent directly: agent mode

1. Type `/` and pick the agent from the list. Agents appear after Help and Clear. You can also type the agent's name without spaces, such as `/SalesForecaster` for an agent named Sales Forecaster.
2. Copilot enters agent mode: a badge with the agent's name appears above the message box, and your messages go to that agent until you leave.
3. When the agent asks you something, the badge shows "waiting for your answer". Type your reply as a normal message.
4. To leave agent mode, click **×** on the badge, start a new conversation, or pick a command that is not an agent.

In agent mode, the **#** list also offers markings. When you refer to a marking, the marked rows are sent to the agent with your message. See [**Referring to parts of the analysis with #**](copilot-context-references.md).

## Approve or stop agent work

Some agents ask before they act:

- **Approval required**: before an agent runs SQL on your live data connection, Copilot shows the SQL. Click **Approve & Run** to run it, or **Reject** to decline. The agent continues either way with the outcome.
- **Paused**: when an agent reaches its limit of steps, Copilot shows what it completed and where it stopped. Click **Continue** to let it go on, or **Stop** to end the task.

## Tools from connected services

Your organization can connect external services to Copilot through the Model Context Protocol (MCP). Their tools are offered to Copilot according to your user groups. Copilot uses them when your question needs their data or actions, together with its own tools. You see the calls in the activity line under the answer, like any other tool.

You do not need to name these tools; ask for the result you want. If a service is unavailable, its tools are left out and Copilot answers with what it has.

## Related topics

- [**Using / commands**](copilot-commands.md)
- [**Searching knowledge bases with @**](copilot-knowledge-bases.md)
- [**Saving and using skills**](copilot-skills.md)
