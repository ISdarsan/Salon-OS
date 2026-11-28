# Architecture

```mermaid
flowchart LR
  UI[React UI] --> API[FastAPI]
  API --> DB[(PostgreSQL RLS)]
  API --> Worker[Guarded worker]
  Worker --> Vision[Vision subprocess]
  Worker --> Orch[LangGraph or classic orchestrator]
  Orch --> Agents[Inventory / Scheduling / Quality / CX]
  Agents --> Proposal[Pending proposal]
  Proposal --> Human[Human approval]
  Human --> Executor[Deterministic executor]
  Executor --> DB
```

## Agent workflow

```mermaid
sequenceDiagram
  participant Worker
  participant Case
  participant Agent
  participant Human
  participant Executor
  Worker->>Case: Detect fact and open case
  Case->>Agent: Route specialist and tools
  Agent-->>Case: Findings and trace
  Agent->>Human: Pending consequential proposal
  Human->>Executor: Approve and supply verified parameters
  Executor->>Case: Audited one-time result
```

## Vision to action

```mermaid
sequenceDiagram
  participant Person
  participant API
  participant Worker
  participant Model
  participant Human
  Person->>API: Upload photo
  API->>Worker: Queue photo
  Worker->>Model: Detect generic units
  Model-->>Worker: Boxes
  Worker->>Case: Count per zone and create S1
  Case->>Human: Proposal
  Human->>Executor: Verified count and approval
  Executor->>DB: Stock adjustment
```

| Agent | Tools | Output | May never |
|---|---|---|---|
| Orchestrator | Routing and conflict tools | Route, escalation, trace | Execute stock or bookings |
| Inventory | Inventory facts and proposals | Recount/reorder proposal | Change stock without approval |
| Scheduling | Availability and assignment facts | Reassignment proposal | Move an appointment without approval |
| Quality | Review and complaint facts | Quality findings | Invent missing customer facts |
| Customer Experience | Complaint/review/contact facts | Follow-up or win-back proposal | Send a real message |

