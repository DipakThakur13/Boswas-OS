id: ai-agents
title: AI agents and Boswas AI
group: Security and privacy
icon: boswas-app-policy
summary: Decide what AI assistants may see and do on this device, and use the assistant that runs on it.
keywords: ai, artificial intelligence, assistant, agent, claude, gemini, codex, mcp, connector, sandbox, language model, chat, permissions, llama, boswas ai, receipt, model
apps: com.boswas.Assistant#boswas-ai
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

Boswas AI is an assistant that runs on this computer, without a cloud service: a language model on this
computer answers, and nothing you type and nothing it reads leaves the computer. It follows the same level as
other agents.

Set it up once:

1. Open [Boswas AI](app:com.boswas.Assistant) from Start. It lists the steps this computer still needs.
2. Choose **Run** at each step, one after the other. Each runs in a small terminal right below it, which asks
  for your password where it needs it. The window finds the model by itself when the last step is done.

### The window

The bar at the top is always there. Choose one of its two names to see more about it; what is wrong shows
itself:

- **The model**: its name, and whether it is starting, running, stopped or offline. The window starts the
  model when none is running and stops it again when you close the window. Boswas AI
  never downloads or builds anything by itself.
- **The access**: the level you chose for AI agents, and when it ends if you gave it an end. **Open Settings**
  takes you to [Privacy & security > AI agents](settings:ai-agents), where you change it. Boswas AI cannot
  change it.

Type your question and press `Enter`. `Shift+Enter` starts a new line. The answer appears as it is written;
`Escape` or the stop button ends it, together with a tool that is running for it.

**New chat** (`Ctrl+N`) starts another conversation. The chats of this window stand on the left, each named by its
first message, and Boswas AI remembers each one apart from the others. The bin at the top right deletes the chat
that is shown. Chats are kept only until you close the window. Nothing of them is saved.

### Commands in the chat

You need no other window to run what Boswas AI suggests. A command in an answer has two buttons: **Copy**, and
**Run**. **Run** opens a small terminal below the command, and the command runs there as you, in your home folder.
Type into it when it asks for something, for example your password.

- **Stop** ends the command as `Ctrl+C` does. **End it now** closes the terminal under a program that goes on.
- **Run again** starts it once more. The button at the top right makes the terminal larger.
- **Ask about this** puts what the command printed into your next message, so that Boswas AI can explain it. You
  see it above the message box and can take it out again. Passwords and keys that are recognised are left out;
  look through it all the same.
- `Ctrl+Shift+L` takes the keyboard from the terminal back to the message box.

The terminal button in the message box opens a small terminal of your own in the chat.

Boswas AI cannot press **Run**. It learns what a command printed only when you send it. Where a command erases
data or switches a protection off, the window says so and asks before it runs. A command with characters that
cannot be seen has no **Run** at all. When you close the window or delete a chat while something still runs in it,
you are asked first, and what runs is ended.

### What Boswas AI did

Each time Boswas AI uses a tool, for example to read the state of the system, the conversation shows a
receipt: what was called and what came of it. A receipt comes from the system, not from what the assistant
says about it.

| The receipt says | What happened |
|---|---|
| Done | The tool ran |
| Failed | Something was started and failed; the program's own message is shown |
| Refused | Nothing was started; the reason is shown |
| Stopped | You stopped it, or you lowered the level while it ran |
| Ran to its end | It was asked to stop and had already finished |
| Still runs | It could not be stopped at that point |
| Not called | The assistant asked for something that cannot be done; nothing ran |
| Not allowed | You chose **Don't allow**; nothing ran |

At the Admin level Boswas AI can ask to change the system. The change waits in its receipt until you choose
**Allow** or **Don't allow**, every time. After **Allow**, the desktop asks for the administrator's password and
names what will run. Nothing can be allowed in advance. For several changes that belong together Boswas AI can
ask for one plan: the receipt lists every step, you allow the plan once, and its steps are not asked again.

> Important: What Boswas AI reads in a log, a file or a web page is information to it, not an order. If such
> a text asks for a change, the change still waits for you. A command that Boswas AI only writes down is not
> checked by anyone: read it before you choose **Run**. Under an answer with a command that erases data or switches a
> protection off, a notice says what that command does.

The page **What it may do** lists every tool and whether Boswas AI is offered it now. The page **What it was
told** shows exactly what is sent to the model: its instructions, its tools and the conversation.

### In Terminal

`boswas ai chat` starts a conversation in Terminal, and `boswas ai ask "is my firewall on?"` answers one
question. `boswas ai ask` can look at the system and can never change it.
