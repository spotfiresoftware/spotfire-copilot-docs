# Referring to parts of the analysis with #

Type **#** in the message box to point Copilot at a specific part of the analysis. A reference tells Copilot which object you mean; it does not change what you are asking for, so you still write the question yourself.

## Add a reference

1. In the message box, type `#`. A list of objects in the analysis opens.
2. Keep typing to narrow the list, for example `#reve` to find a column named Revenue.
3. Use the arrow keys and press Enter, or click an item, to add it. It appears as a highlighted tag in your message.
4. Write your question around it and send the message.

For example: "What trends do you see in #Sales by Region?" or "Create a histogram of #Order Value".

You can add several references to one message. Each object can be added once.

## What you can refer to

- Pages
- Visualizations
- Data tables
- Columns
- Data functions
- Markings, when you are working with an agent in agent mode; the marked rows are sent to the agent. See [**Agents and external tools**](copilot-agents-and-tools.md).

You can also drag a visualization, or columns, into the message box to add them as references.

## Include a question

If you send only references with no question, Copilot asks you to add one, for example: `What trends do you see? #MyPage`.

## When to use references

You do not need # to name things; Copilot can find a chart or column you name in words. References help when:

- Several objects have similar names.
- You want an answer about a page or visualization that is not the active one.
- You want to be sure Copilot uses a particular table or column.

## Related topics

- [**Asking questions about your data**](copilot-asking-about-data.md)
- [**Searching knowledge bases with @**](copilot-knowledge-bases.md)
- [**Using / commands**](copilot-commands.md)
