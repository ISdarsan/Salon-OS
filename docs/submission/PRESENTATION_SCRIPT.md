# SalonOS presentation script (about 7 minutes)

**[DO]** = what you click. The other text = what you say.

## Before you go in
- Keep the demo running. Do not reset. Plug in the laptop.
- Sign in as Admin. Open tabs: home, Cases, the counted photo.
- Take screenshots of each screen as a backup.

## 1. Problem (45 sec)
"Good morning. My project is SalonOS, a Multi-Agent Salon Operations Command Centre.

A salon owner with more than one branch has daily problems. Shelf stock does not match the records. A stylist is on leave but still has a booking. A customer gives a bad rating and nobody follows up. Products run short before bookings. Regular customers stop coming.

These are usually found late, because the information is in different places."

## 2. Solution (45 sec)
"SalonOS puts salon operations in one system: bookings, billing, inventory, staff, payroll, expenses, complaints and reports.

On top of that, AI agents watch for problems and suggest what to do. The main rule is: **the AI only proposes, a person decides.**"

## 3. Product tour (1 min)
**[DO]** Show the Admin home page. Open the branch selector. Open the menu.

"This is the owner's view across branches. There are different roles: Admin, Manager, HR, Accountant, Staff and Customer. Each sees what the role is allowed to see. Customers can also book from a public page. Permissions are checked in the server and again in the database."

## 4. Agents (1 min 30 sec)
**[DO]** Open **Cases**.

"A background worker detects business events and opens these cases by itself. There is one orchestrator, built with LangGraph, and four specialist agents: inventory, scheduling, quality and customer experience."

**[DO]** Open the stylist-away case (S2). Show the findings, agent steps and proposal.

"Here a stylist has approved leave, but there is a confirmed booking. The facts come from code, not from the AI's guess. The orchestrator sends it to the right agent, and the agent proposes an action. Nothing happens until an authorised person approves."

**[DO]** Briefly show the low-rating and low-stock cases. **Do not approve S2 to S5.**

"The same flow handles a low rating, a product shortage and customers who may not return. The language model, Gemma, runs locally through Ollama. If it cannot write a draft message, the facts and proposal still come from code."

## 5. Shelf photo (1 min 30 sec)
**[DO]** Open **Shelf photos**, then a photo marked **Counted**. Do not depend on a live upload.

"A staff member uploads a shelf photo. A Faster R-CNN model counts the items in a marked zone. I processed this one earlier. The count is only evidence. It does not change stock by itself.

The model counts items; it does not identify which product they are. The product is assigned to the zone."

**If S1 is open and you rehearsed it:** open S1, show stock unchanged, approve, enter the count **you counted yourself**, run, show the stock change.
"A person verifies the real count before stock is adjusted."

**If S1 is not open:** say
"When the count is lower than the stock record, the system opens a case. A person must approve and verify it before stock changes."

## 6. Technology and safety (45 sec)
"The frontend is React and TypeScript. The backend is FastAPI. The database is PostgreSQL with row-level security, which separates the data. Approved actions are run by normal code, once, and are recorded in an audit trail."

## 7. Results and limits (45 sec)
"I want to be clear about the results.
- In an earlier test run, all five scenarios were detected and produced proposals, and no action ran without approval.
- In a small load test on this laptop, 95 percent of read requests finished within 234 milliseconds.
- For shelf counting, 73.1 percent of zones were within one item, on only 13 photos. My target was 90 percent, so **it is not met yet**.

This is a working local prototype with made-up business data. It is not in real use yet. Full final testing, security setup, hosting, and data and model licence checks are still pending."

## 8. Close (20 sec)
"Next, I will improve the counting with more photos, finish testing, and then run a pilot with a salon. SalonOS helps the owner notice problems early, while people stay in control. Thank you. I am ready for your questions."

## Likely questions
**Why more than one agent?** "Each has a narrow job and limited tools, so it is easier to control and check. The orchestrator decides who handles the case."

**What if the AI is wrong?** "It only proposes. Code checks its figures, and a person approves before anything runs."

**Why a local model?** "No paid service is needed and the prompts stay on this computer. The limit is that the small model sometimes gives no draft."

**Is the data real?** "The business data is made up. The shelf photos used to measure counting are real local photos."

**Why is accuracy low?** "The photo set is small, and products can be hidden behind each other. I need more varied photos and a separate test set."

**Can a salon use it now?** "Not yet. First I need the remaining testing, secure hosting, real business settings and licence checks, then a small pilot."

**What was your hardest part?** Answer from your own experience.

**Did you use AI tools to build it?** Answer truthfully, and name what you decided and tested yourself.

**You don't know an answer:** "I have not tested that yet, so I don't want to claim it."

## If something breaks
Say: "The local demo is slow right now, so I will show the result I captured earlier." Show your screenshot. Say it is a screenshot. Do not restart or reset during the talk.
