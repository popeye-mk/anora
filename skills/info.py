"""Info skills: ask, define, news, calculator, ollama, explain_why."""

import os
import subprocess
import xml.etree.ElementTree as ET

import requests


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_ask(args, speaker):
    rt = _rt()
    del speaker
    question = (args or "").strip()
    if not question:
        return rt.CommandResult(False, "Use: ask <question>")

    # Try Ollama first if enabled
    llm_answer = rt.try_local_llm(question)
    if llm_answer:
        return rt.CommandResult(True, llm_answer)

    answer = rt.online_quick_answer(question)
    if answer:
        return rt.CommandResult(True, answer)
    return rt.CommandResult(True, "I couldn't find a solid answer online. Try: Anora search " + question)


def skill_calculator(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        if os.name == "nt":
            subprocess.Popen(["calc.exe"])
            return rt.CommandResult(True, "Opening Calculator.")
        return rt.CommandResult(False, "Calculator shortcut is Windows only.")
    except Exception as exc:
        return rt.CommandResult(False, f"Could not open Calculator: {exc}")


def skill_ollama(args, speaker):
    """Manage the Ollama local LLM integration at runtime."""
    rt = _rt()
    del speaker
    cmd = (args or "").strip().lower()

    if cmd in ("on", "enable"):
        rt.CFG["local_llm_enabled"] = True
        return rt.CommandResult(True, f"Ollama enabled. Model: {rt.CFG.get('ollama_model', 'llama3.2:3b')}")

    if cmd in ("off", "disable"):
        rt.CFG["local_llm_enabled"] = False
        return rt.CommandResult(True, "Ollama disabled. Using local and online fallbacks.")

    if cmd.startswith("model "):
        model = cmd[6:].strip()
        if not model:
            return rt.CommandResult(False, "Provide a model name, e.g.: ollama model llama3.2:3b")
        rt.CFG["ollama_model"] = model
        return rt.CommandResult(True, f"Ollama model set to {model}.")

    if cmd == "status":
        enabled = rt.CFG.get("local_llm_enabled", False)
        model = rt.CFG.get("ollama_model", "llama3.2:3b")
        url = rt.CFG.get("ollama_url", "http://127.0.0.1:11434/api/chat")
        return rt.CommandResult(True, f"Ollama: {'enabled' if enabled else 'disabled'} | model: {model} | url: {url}")

    # Default: show status
    enabled = rt.CFG.get("local_llm_enabled", False)
    model = rt.CFG.get("ollama_model", "llama3.2:3b")
    return rt.CommandResult(
        True,
        f"Ollama is {'enabled' if enabled else 'disabled'}. Model: {model}.\n"
        "Use: ollama on | ollama off | ollama model <name> | ollama status"
    )


def skill_define(args, speaker):
    rt = _rt()
    del speaker
    word = (args or "").strip().split()[0] if (args or "").strip() else ""
    if not word:
        return rt.CommandResult(False, "Use: define <word>")
    try:
        url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{requests.utils.quote(word)}"
        resp = rt.request_with_retry(url, max_retries=2, timeout=6)
        if not resp:
            return rt.CommandResult(False, f"Definition service unavailable for '{word}'. Try again shortly.")
        data = resp.json()
        meanings = data[0].get("meanings", [])
        if not meanings:
            return rt.CommandResult(False, f"No definition found for '{word}' in the dictionary.")
        part = meanings[0].get("partOfSpeech", "")
        defs = meanings[0].get("definitions", [])
        definition = defs[0].get("definition", "") if defs else ""
        example = defs[0].get("example", "") if defs else ""
        result = f"{word} ({part}): {definition}"
        if example:
            result += f'  Example: "{example}"'
        return rt.CommandResult(True, result)
    except Exception as exc:
        return rt.CommandResult(False, f"Define failed: {str(exc)[:50]}. Check your internet connection.")


def skill_news(args, speaker):
    rt = _rt()
    topic = (args or "").strip() or "technology"
    if not rt.require_approval("news", topic, speaker):
        return rt.CommandResult(False, "Cancelled.")
    try:
        if topic.lower() in ("tech", "technology"):
            url = "https://feeds.bbci.co.uk/news/technology/rss.xml"
        else:
            url = f"https://news.google.com/rss/search?q={requests.utils.quote(topic)}&hl=en-GB&gl=GB&ceid=GB:en"
        resp = rt.request_with_retry(url, max_retries=2, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        if not resp:
            return rt.CommandResult(False, f"News service unavailable for '{topic}'. Please try again shortly.")
        root = ET.fromstring(resp.content)
        items = root.findall(".//item")[:5]
        if not items:
            return rt.CommandResult(False, f"No news items found for '{topic}'.")
        lines = [f"Top {len(items)} headlines ({topic}):"]
        for item in items:
            title_el = item.find("title")
            if title_el is not None and title_el.text:
                lines.append(f"- {title_el.text.strip()}")
        return rt.CommandResult(True, "\n".join(lines))
    except Exception as exc:
        return rt.CommandResult(False, f"News fetch failed: {str(exc)[:50]}. Check your internet connection.")


def skill_explain_why(args, speaker):
    """Explain the reasoning behind the last answer.

    Retrieves the last reasoning trace (multi-step chain) and/or the last
    conversation turn and presents the reasoning chain and sources in
    natural language.
    """
    rt = _rt()
    del args, speaker

    from anora_core.knowledge.reasoning import get_last_reasoning_trace

    trace = get_last_reasoning_trace()
    if trace is not None:
        return rt.CommandResult(True, _format_reasoning_explanation(trace))

    # Fallback: summarise from conversation history.
    from anora_core.workflow.approval import conversation_get

    history = conversation_get()
    last_assistant = None
    for turn in reversed(history):
        if turn.get("role") == "assistant":
            last_assistant = turn.get("text", "")
            break

    if last_assistant:
        return rt.CommandResult(
            True,
            f"My last answer was based on available context. "
            f"Here is what I said: {last_assistant}",
        )

    return rt.CommandResult(True, "I don't have a previous answer to explain.")


def _format_reasoning_explanation(trace):
    """Build a natural-language explanation from a ReasoningTrace."""
    lines = [f"Here is how I answered \"{trace.query}\":"]
    for step in trace.steps:
        status_label = {"completed": "done", "failed": "failed", "pending": "pending"}.get(
            step.status, step.status,
        )
        line = f"  Step {step.number}: {step.goal} ({status_label})"
        if step.source:
            line += f" — source: {step.source}"
        if step.source_urls:
            line += f" [{', '.join(step.source_urls)}]"
        if step.findings:
            line += f"\n    Finding: {step.findings[:200]}"
        lines.append(line)
    if trace.answer:
        lines.append(f"Final answer: {trace.answer[:300]}")
    lines.append(f"Total time: {trace.total_elapsed_seconds:.1f}s")
    if trace.from_cache:
        lines.append("(This answer was retrieved from cached reasoning.)")
    return "\n".join(lines)


SKILLS = [
    {
        "name": "ask",
        "fn": skill_ask,
        "aliases": [
            "question", "qa", "answer", "tell me about", "i have a question",
            "i want to know", "can you answer",
        ],
    },
    {
        "name": "calculator",
        "fn": skill_calculator,
        "aliases": [
            "calc", "open calculator", "open calc", "launch calculator", "start calculator",
        ],
    },
    {
        "name": "ollama",
        "fn": skill_ollama,
        "aliases": [
            "local llm", "llm", "ollama status", "ollama on", "ollama off",
            "enable ollama", "disable ollama",
        ],
    },
    {
        "name": "define",
        "fn": skill_define,
        "aliases": [
            "definition", "meaning", "what does", "define word", "what is the meaning of",
        ],
    },
    {
        "name": "news",
        "fn": skill_news,
        "aliases": [
            "headlines", "latest news", "what's in the news", "news today",
            "current news", "show news",
        ],
    },
    {
        "name": "explain_why",
        "fn": skill_explain_why,
        "aliases": [
            "why did you say that", "explain why", "how do you know",
            "reasoning", "show reasoning", "explain your answer",
            "why do you say that", "what is your reasoning",
        ],
    },
]
