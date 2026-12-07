# Searching knowledge bases with @

Knowledge bases are collections of documents that your organization has made searchable, such as engineering guides, policies or product information. Copilot can search them and answer from what they say, citing the sources.

Which knowledge bases you see is set by your administrator. If the @ list is empty, none are available to you.

## Pick knowledge bases for a question

1. In the message box, type `@`. A list of the knowledge bases available to you opens.
2. Keep typing to narrow the list, then press Enter or Tab, or click a knowledge base, to add it. It appears as a highlighted tag in your message.
3. Add more knowledge bases if you want, then write your question and send it.

For example: "What is the recommended completion procedure for horizontal wells? @Well Completion Engineering".

When you pick knowledge bases, Copilot searches each of them before it answers, answers from the passages it finds, and cites their sources. It can combine what it finds with your data and the analysis in the same answer, for example to compare your figures with a target from a policy document.

## Without picking a knowledge base

You do not always need @. When your question is about material that one of your knowledge bases holds, Copilot can decide to search it on its own. Picking knowledge bases with @ makes sure they are searched.

## Ask only the knowledge bases: /kb

To get an answer based only on knowledge-base passages, start your message with `/kb` (or `/knowledgebase`), pick one or more knowledge bases with @, and add your question:

`/kb What is well completion? @Well Completion Engineering`

If you leave out the @ selection or the question, Copilot tells you what is missing. If nothing relevant is found, Copilot says so rather than guessing.

## Tips

- Use the terms your documents use; a focused question finds better passages.
- If an answer seems incomplete, ask Copilot to search again with different terms, or pick another knowledge base.
- The Spotfire and Copilot documentation is not a knowledge base you pick; Copilot searches it on its own. See [**Documentation answers and citations**](copilot-documentation-and-citations.md).

## Related topics

- [**Referring to parts of the analysis with #**](copilot-context-references.md)
- [**Using / commands**](copilot-commands.md)
