id: ai-agents
title: AI agents and Boswas AI
group: Security and privacy
icon: boswas-app-policy
summary: Decide what AI assistants may see and do on this device, and use the assistant that runs on it.
keywords: ai, artificial intelligence, assistant, agent, claude, gemini, codex, mcp, connector, sandbox, language model, chat, permissions, llama
---
AI coding assistants and other AI agents can work with Boswas OS through the **Agent Connector**. You decide how
much they may do. A new device allows nothing.

## Choosing what agents may do

Open [Privacy & security > AI agents](settings:ai-agents), or use the `boswas agents` command in Terminal.

| Level | What an agent may do |
|---|---|
| Off | Nothing |
| Read | Look at the state of the system: versions, settings, what is installed |
| Interact | Also start applications and open pages of Settings for you |
| Admin | Also ask for changes to the system. Every change is shown to you first, and you confirm it with your password |

- `boswas agents` shows the level; `boswas agents read`, `interact`, `admin` and `off` set it.
- Add `--for 2h` to make a choice end by itself, for example `boswas agents admin --for 2h`.
- Turning agents off, or choosing a lower level, also stops what an agent is doing at that moment.
- Your organisation's policy can limit the level; the page then says so.

## Your system log

No level gives an agent your system log, because a log can hold names and addresses. `boswas agents logs preview`
shows what an agent would be given; `boswas agents logs on` allows it and `off` takes it back.

## What an agent never gets

Passwords, recovery keys and other secrets are never given to an agent, at any level. Everything an agent did is
written to a record on your device that you can read on the AI agents page.

## Running an agent safely

`boswas sandbox run -- PROGRAM` starts an agent shut in with one project folder: the rest of the system is
read-only to it. `boswas sandbox undo` puts the project back as it was before the agent changed it.

## Boswas AI

Boswas AI is an assistant that runs on this computer, without a cloud service.

1. `boswas ai setup` prepares it once, and `boswas ai pull NAME` fetches a language model (`boswas ai models`
  lists them; `boswas ai doctor` says what this computer can run).
2. `boswas ai chat` starts a conversation in Terminal.
3. `boswas ai ask "is my firewall on?"` answers one question.

Boswas AI follows the same level as other agents. `boswas ai ask` can look at the system and can never change
it.

> Note: Boswas AI has no window of its own yet; it works in Terminal.
