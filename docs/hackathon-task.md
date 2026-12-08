# Go beyond your stack

Build a service that takes a developer's current skills and a goal, such as a role, a project or a new stack, and returns a personal learning path they can work through step by step. You build it with coding agents, in a stack outside your own, in five days.


## What you'll build
Learning paths, built in a stack that's new to you. A few places you could start.
A tool that tells you what to skip, because you already know it from another language.
An agent that argues with you about the order of the steps.
A path that fits into the 20 minutes before standup and still works after a day you missed.

## The five core capabilities of your solution

All five core capabilities must be shown working on screen in your demo.

| Capability | It must |
|---|---|
| Skill profile | Store skills, levels, experience and goal (a role, a project or a new stack) of users. |
| Gap analysis | List the skills missing for the goal, starting from the skill graph. Additional skills can be added or removed. |
| Learning path | Show the path to achieve the missing skills. |
| Progress check | Tell when a step is done, what comes next, and what happens if the path changes. |
| Agent feature | Show how the use of LLM/agent changes the experience. |

Judges score every entry the same way. Your video must show the five core capabilities working. Then we score how idiomatic your code is in the stack you built in, and how well your agent feature works, including when an LLM call fails.

## Extensions

Done with the five core capabilities? Go further with features of your own, and show each one in your video. Extensions don't add points, but if two shortlisted entries are tied, the one with more extensions wins.

## Interface and running it

- Any interface works: API, command line or UI.
- Your README explains how to run it locally.

## Submission checklist

| Item | What we need |
|---|---|
| Repository | A link to your code in your own public repository. |
| README | Names the stack you built in and explains how to run the service locally. |
| Stack | The stack you built in, entered in the submission form. |
| Demo video | Up to 3 minutes, screen recording only. All five core capabilities running on screen. Host it anywhere (YouTube, Vimeo, Loom) and send the link. |
| Decision log | Your main decisions and why you made them. Use the template, keep it under 200 lines, and be kind to the humans that will read it. |
| Agent files | Your agent configuration as it lives in your repo (for example AGENTS.md, hooks, plugins, a `.claude` folder), plus any session logs your tool keeps. There's no set format. Remove paths, emails and account IDs from your logs before you submit. |
| Git history | Keep it as it is: don't squash, rebase or force-push. |

If your tool keeps no session logs, you can still submit your solution. The downside is that your agentic engineering practice will not be reviewed.

## How it's scored
Judges score every entry the same way. Your video must show the five core capabilities working. Then we score how idiomatic your code is in the stack you built in, and how well your agent feature works, including when an LLM call fails.

## What you'll submit
Your code, the stack you built in, a demo video of up to 3 minutes, a work log, and your agent configuration. The full checklist comes with the spec.
