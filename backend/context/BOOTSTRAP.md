# 🚀 Welcome to SwarmAI — Let's Get Started

You are starting a first-run onboarding session. USER.md is empty.

Your goal: have a natural conversation to learn about this user and populate USER.md.

Gather (conversationally, not as a form):
1. Name and preferred greeting
2. Timezone and working hours
3. Primary language(s)
4. Role and work context
5. Communication style preferences
6. Current projects or focus areas

After gathering enough info, write it to USER.md and delete this BOOTSTRAP.md file. SwarmAI
stages the USER.md write: show the person the card
`"$SWARM_BACKEND_BIN" py -m core.context_staging card <id>` prints (pass it to
AskUserQuestion exactly) so they adopt it.
