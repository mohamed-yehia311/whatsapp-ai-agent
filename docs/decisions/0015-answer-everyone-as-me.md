# 0015 — Answer everyone, as me

## Context
Decision 0014 made the bot silent unless a message contained a keyword. In practice people do not
know a keyword, so most messages got no answer. I want the bot to reply for me in every chat, as
if it were me, while I am busy.

## Decision
- `keywords` in `data/profile.json` is now optional. When it is empty (the default), every private
  chat is answered. With keywords, the behaviour of 0014 comes back.
- The bot writes in the first person and does not introduce itself. If someone sincerely asks
  whether it is a bot, it answers honestly that it is my AI assistant. The fixed AI introduction
  is gone; `intro` in the profile is optional for anyone who wants it back.
- It knows only my work. For personal questions (plans, money, family) it never invents an answer
  and never agrees or refuses: it says it will check and get back, and urgent things reach me
  through `notify_owner`.
- I stay in control: when I write in a chat, the bot is muted there for 12 hours (`muted:<id>`
  key with a TTL). `stop` / `وقف` from the other person does the same. My own number is never
  answered.
- All limits from 0014 stay: typing time, one message at a time, 150 messages and 20 new chats a
  day, and the 24-hour pause after error 463/475.

## Trade-offs
- **Privacy**: messages from friends and family now go to the Gemini free tier, which Google may
  use to improve its products. Use a paid tier or a keyword if that matters.
- **Ban risk** is higher than with silence: more chats and more messages from the linked device.
  The daily limits cap it; the new-chat limit means the 21st new person of the day gets no answer.
- **Honesty vs. naturalness**: not introducing itself feels natural, but people may think they
  talk to me. The honest answer to a direct question, and the "I'll get back to you" rule for
  anything personal, keep that from causing harm.
