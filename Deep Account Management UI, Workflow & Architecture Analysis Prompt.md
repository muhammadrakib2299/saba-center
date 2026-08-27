# Deep Exploration, UI/UX Research, Workflow Design & Architecture Prompt

You are working on an existing application.

I need you to **deeply explore, understand, analyze, research, design, and then implement improvements** based on the actual existing application.

Do NOT immediately start coding.

Your first responsibility is to understand the existing system completely — including the current UI, frontend architecture, backend architecture, APIs, database, account workflows, synchronization workflows, and related functionality.

The goal is to build a **professional, simple, scalable, powerful Account Management experience** without making the UI unnecessarily complicated.

---

# 1. VERY IMPORTANT — WORK IN THIS ORDER

Follow this sequence strictly:

```text
Explore
  ↓
Understand
  ↓
Trace Existing Workflows
  ↓
Research Reference UIs
  ↓
Analyze Current Problems
  ↓
Design Better UX
  ↓
Design Backend/Data Architecture
  ↓
Validate Against Existing Code
  ↓
Document the Plan
  ↓
Implement
  ↓
Test
  ↓
Polish
```

Do not skip directly from exploration to implementation.

Do not make architectural assumptions without checking the actual source code.

---

# 2. Explore the Current Application

Start with:

`http://127.0.0.1:8765/profile`

Open the page in the browser and inspect it **slowly from top to bottom**.

Do not only look at the page visually.

Understand what the page actually does.

Inspect every:

- Section
- Container
- Card
- Button
- Icon
- Dropdown
- Modal
- Drawer
- Form
- Input
- Toggle
- Table
- List
- Badge
- Status indicator
- Tooltip
- Notification
- Empty state
- Loading state
- Error state
- Success state
- Animation
- Hover interaction
- Responsive behavior
- Navigation
- API interaction

For every interactive element, determine:

1. What happens when the user clicks it?
2. What frontend function handles it?
3. Which API is called?
4. Which backend controller handles it?
5. Which backend service handles it?
6. What database data is changed/read?
7. What response comes back?
8. How does the UI update?
9. What happens on failure?
10. What happens while loading?
11. What happens if the user repeats the action?

Trace important workflows end-to-end.

For example:

```text
User Action
    ↓
UI Component
    ↓
Frontend Handler
    ↓
API Request
    ↓
Backend Controller
    ↓
Backend Service
    ↓
Database / External Provider
    ↓
Response
    ↓
Frontend State
    ↓
UI Update
```

---

# 3. Explore the Entire Related Codebase

Do not limit the investigation to `/profile`.

Find everything related to:

- Accounts
- Profiles
- Connections
- Authorization
- Authentication
- Bots
- Groups
- Conversations
- Messages
- Sync
- Migration
- Prices
- Background jobs
- Cron jobs
- Queues
- Workers
- APIs
- Database models
- External provider integrations

Inspect the actual source code.

Look for existing:

- Components
- Hooks
- Services
- API clients
- Controllers
- DTOs
- Database models
- Schemas
- Repositories
- Jobs
- Workers
- Cron implementations
- Queues
- Webhooks
- Error handling
- Retry mechanisms
- Logging
- Caching
- Pagination
- Search
- Filtering

Before creating anything new, determine whether an existing implementation can be reused.

---

# 4. Trace Existing Account Workflows

Understand exactly how the current application handles:

### Account creation

```text
Create Account
→ Account Stored
→ Connect
→ Authorization
→ Connection Established
```

### Reconnection

```text
Existing Account
→ Reconnect
→ Authorization
→ Credentials/session updated
→ Account becomes connected
```

### Disconnect

```text
Connected Account
→ Disconnect
→ Confirmation
→ Provider/session disconnected
→ Local state updated
```

### Synchronization

Understand exactly what currently happens when:

- User clicks Sync
- Account connects
- Conversation sync starts
- Bot sync starts
- Group sync starts
- Background sync runs
- Sync fails
- Sync partially succeeds
- Provider returns an error
- Provider rate-limits the application

Document the actual behavior.

---

# 5. Explore ALL Reference URLs

You MUST explore every URL below.

Do not simply read the page title.

Open every page and inspect the UI/components visually.

These references are being provided specifically to help establish the visual language and UX patterns for this application.

## GrayGrids

- https://graygrids.com/components/bootstrap/profiles
- https://graygrids.com/components/bootstrap/toggles
- https://graygrids.com/components/bootstrap/list-styles
- https://graygrids.com/components/bootstrap/cards

Study:

- Profile cards
- Account presentation
- Avatar treatment
- Card hierarchy
- Buttons
- Status presentation
- Lists
- Toggle patterns
- Spacing
- Typography
- Responsive behavior

---

## FlyonUI

- https://flyonui.com/docs/advanced-forms/toggle-password/
- https://flyonui.com/docs/overlays/modal/
- https://flyonui.com/docs/mockups/browser/
- https://flyonui.com/docs/third-party-plugins/animation/
- https://flyonui.com/docs/forms/input/?theme=light
- https://flyonui.com/docs/forms/join/?theme=light

Study:

- Form UX
- Inputs
- Input groups
- Password/toggle interactions
- Modal behavior
- Modal hierarchy
- Browser/mockup presentation
- Animation
- Micro-interactions
- Form validation
- Focus states
- Error states
- Success states

---

## DaisyUI

- https://daisyui.com/components/theme-controller/
- https://daisyui.com/components/toggle/
- https://daisyui.com/components/swap/
- https://daisyui.com/components/otp/
- https://daisyui.com/components/file-input/
- https://daisyui.com/components/countdown/
- https://daisyui.com/components/card/
- https://daisyui.com/components/breadcrumbs/
- https://daisyui.com/components/accordion/
- https://daisyui.com/components/alert/

Study:

- Theme/controller patterns
- Toggles
- Swap interactions
- OTP UI
- File upload UI
- Countdown/status UI
- Cards
- Breadcrumbs
- Accordions
- Alerts
- Component composition
- Responsive behavior
- State changes
- Animation
- Accessibility

---

# 6. Do NOT Copy the Reference Designs Blindly

The reference websites are inspiration only.

Do not simply copy their components.

Instead identify:

### What is good?

### Why is it good?

### Where could it fit?

### What should NOT be used?

### What can be simplified?

### What is compatible with the current application?

### What would make the application feel more professional?

Create a mental/UI pattern library from the research.

For example:

```text
Pattern
→ Reference
→ Why useful
→ Where to use
→ Adaptation required
```

---

# 7. Main Objective — Transform `/profile` Into an Account Management Center

The `/profile` page should become a complete **Account Management Center**.

It needs to support multiple connected accounts.

Users should be able to:

- Create accounts
- Add accounts
- Connect accounts
- Authorize accounts
- Reconnect accounts
- Disconnect accounts
- Edit account information
- View account details
- Manage bots
- Manage groups
- Manage conversations
- Select conversations
- Sync selected data
- Trigger manual sync
- Monitor automatic sync
- View synchronization status
- View important account information

The experience must remain simple.

---

# 8. Account Profile Card

Each account should have a professional Account Profile Card.

Potential information:

- Avatar/profile picture
- Account name
- Username
- Account ID
- Account type
- Provider
- Connection status
- Authorization status
- Last connected
- Last sync
- Next sync
- Number of conversations
- Number of selected conversations
- Number of bots
- Number of groups
- Number of messages
- Sync health
- Error status

But do NOT put everything visibly into the card.

Use information hierarchy.

### Primary information

Show immediately.

### Secondary information

Show in compact metadata.

### Advanced information

Show through View / More / Details.

---

# 9. Account Card Actions

Possible actions:

- View
- Edit
- Connect
- Reconnect
- Disconnect
- Sync Now
- Sync Conversations
- Manage Bots
- Manage Groups
- Manage Conversations
- Authorization
- More

Think carefully about which actions should be:

### Primary CTA

### Secondary action

### Context menu

### Conditional action

For example:

A disconnected account should not show "Disconnect".

A connected account should not show "Connect" as the primary action.

An account requiring authorization should prioritize "Authorize".

An account currently syncing should prioritize showing sync progress instead of allowing duplicate sync operations.

Design the action system around account state.

---

# 10. Multiple Account Management

The user must be able to manage multiple accounts from the profile page.

Design a clean experience for:

```text
Profile
│
├── Account Summary
│
├── Connected Accounts
│   ├── Account A
│   ├── Account B
│   ├── Account C
│   └── ...
│
└── Add Account
```

Think about:

- Sorting
- Searching
- Filtering
- Status filtering
- Account grouping
- Account health
- Bulk operations if useful

Do not add features merely because they sound advanced.

Only add features that improve real usability.

---

# 11. Add Account Workflow

Design the best workflow for:

```text
Add Account
    ↓
Account Information
    ↓
Create Account
    ↓
Connect
    ↓
Authorization
    ↓
Connection Verification
    ↓
Load Bots / Groups / Conversations
    ↓
User Selection
    ↓
Initial Sync
    ↓
Account Ready
```

Determine whether this should use:

- Modal
- Drawer
- Wizard
- Dedicated page

Choose based on the complexity of the actual application.

---

# 12. Authorization UX

Handle all authorization states.

### Normal

`Connected`

### Authorization required

`Authorization Required`

### Expired

`Authorization Expired`

### Reconnecting

`Reconnecting...`

### Failed

`Connection Failed`

### Disconnected

`Disconnected`

### Provider unavailable

`Service Temporarily Unavailable`

Each state should have an appropriate action.

Avoid exposing unnecessary technical error messages.

Advanced technical details can be available under a details/error section.

---

# 13. Bots Management

After connecting an account, allow the user to:

- View bots
- Search bots if necessary
- Select bots
- Deselect bots
- See bot status
- See bot metadata
- Sync selected bots
- See last sync
- See sync state

Think carefully about whether bot management belongs in:

- Account card
- Drawer
- Modal
- Account details page
- Dedicated tab

Choose the best UX.

---

# 14. Groups Management

Allow:

- View groups
- Search groups
- Select groups
- Deselect groups
- View group metadata
- Sync selected groups
- View synchronization state

Again, choose the cleanest UI architecture.

---

# 15. Conversation Management

This is a major part of the system.

Users should be able to:

- View conversations
- Search conversations
- Filter conversations
- Select conversations
- Deselect conversations
- Bulk select
- Sync selected conversations
- View conversation status
- View last sync
- View bot/group relationship
- View activity
- View price-related information

For large datasets, consider:

- Server-side search
- Server-side filtering
- Pagination
- Cursor pagination
- Virtualized rendering

Choose based on actual data size.

---

# 16. Automatic Synchronization Requirements

Design a reliable synchronization architecture.

### Every 15 minutes

Connected accounts should automatically synchronize.

However, do NOT blindly download all conversation history every 15 minutes.

Use incremental synchronization.

If an account has **100+ conversations**, the initial/large migration should synchronize approximately the **last 3 days of conversation history** for each relevant conversation.

The system should:

- Avoid duplicate data
- Use incremental updates
- Store synchronization state
- Track checkpoints
- Store timestamps
- Handle pagination
- Handle failures
- Retry safely
- Respect provider rate limits

---

# 17. Hourly Full Conversation Sync

Every hour:

Synchronize conversation data more broadly.

This should include:

- All conversations
- Selected conversations
- Relevant updated messages
- Price updates
- Conversation metadata
- Other required account data

Persist everything necessary into the database.

Record:

- Sync start
- Sync completion
- Sync type
- Account
- Records discovered
- Records processed
- Records updated
- Records skipped
- Records failed
- Errors
- Duration

---

# 18. Think Carefully About the Meaning of "15 Minutes" and "1 Hour"

Do not simply create two cron jobs because the requirement says 15 minutes and 1 hour.

Analyze the existing synchronization architecture.

Determine whether the best architecture is:

```text
Scheduler
    ↓
Queue
    ↓
Sync Job
    ↓
Worker
    ↓
Provider API
    ↓
Database
```

or a simpler architecture.

Consider:

- Cron
- Queue
- Worker
- Batch processing
- Concurrency
- Rate limits
- Retries
- Locks
- Idempotency
- Checkpoints
- Deduplication
- Failure recovery

Use the simplest reliable solution.

---

# 19. Database Architecture

Inspect the existing database before making changes.

Determine what already exists.

Potential entities could include:

```text
Accounts
Connections
Authorizations
Bots
Groups
Conversations
Messages
Selected Conversations
Sync Runs
Sync Jobs
Sync Logs
Sync Errors
Sync Checkpoints
Price Updates
```

But do NOT automatically create all of these.

First inspect the current schema.

Then determine:

### What already exists

### What should be reused

### What needs modification

### What genuinely needs to be added

Keep the data model clean.

---

# 20. Sync Auditability

Every synchronization operation should be traceable.

Example:

```text
Account: Example Account
Sync Type: Incremental Conversation Sync
Started: 16:00:02
Completed: 16:01:14
Duration: 72 seconds

Conversations Found: 328
Processed: 328
Updated: 42
Skipped: 286
Failed: 0

Status: Successful
Next Sync: 16:15
```

This information should exist in the backend/database.

The UI should expose an understandable version of it.

---

# 21. Account Detail Page

When the user clicks:

**View**

open a dedicated account detail page.

For example:

`/profile/accounts/:accountId`

Use the application's existing routing conventions if different.

This page should show the complete connected account.

---

# 22. Account Detail Page Structure

Think about a structure such as:

```text
Account Details
│
├── Breadcrumb
│
├── Account Header
│   ├── Avatar
│   ├── Account Name
│   ├── Username
│   ├── Status
│   ├── Actions
│   └── Sync Status
│
├── Overview
│   ├── Conversations
│   ├── Bots
│   ├── Groups
│   ├── Messages
│   └── Sync Health
│
├── Account Information
│
├── Bots
│
├── Groups
│
├── Conversations
│
└── Synchronization History
```

Do not assume this exact structure.

Design the final structure after studying the application and reference UIs.

---

# 23. Conversation Table/List

Display conversations row-by-row.

Potential columns:

- Conversation
- Type
- Participants
- Bot
- Group
- Last Message
- Last Activity
- Last Sync
- Selected
- Sync Status
- Price/Data Status
- Actions

Keep the table clean.

Do not overload it.

Use progressive disclosure for additional information.

---

# 24. Conversation Search

Provide:

- Search
- Filters
- Sorting
- Pagination
- Status filtering
- Bot filtering
- Group filtering
- Selected/unselected filtering
- Sync-status filtering
- Date/activity filtering

Use debounced search where appropriate.

Use server-side filtering when the dataset is large.

---

# 25. Conversation Detail

When the user opens a conversation, determine whether the best UX is:

- Drawer
- Modal
- Dedicated page

It should potentially show:

- Conversation information
- Participants
- Full message history
- Bot
- Group
- Price information
- Sync information
- Last synchronization
- Changes
- Errors
- Metadata

Keep the interface readable.

---

# 26. UI State Design

Design every state.

## Account states

- Empty
- Created
- Connecting
- Connected
- Authorization required
- Authorization expired
- Disconnected
- Reconnecting
- Syncing
- Sync completed
- Sync failed
- Partial sync
- Rate limited
- Provider unavailable

## Conversation states

- Loading
- Empty
- Searching
- Syncing
- Synced
- Failed
- Partial
- Selected
- Unselected

## Action states

Every action should have:

- Idle
- Loading
- Success
- Failure
- Retry where appropriate

---

# 27. UX Principles

The final UI should be:

- Clean
- Simple
- Professional
- Modern
- Fast
- Consistent
- Scalable
- User-friendly

Use:

- Strong visual hierarchy
- Clear primary actions
- Progressive disclosure
- Consistent spacing
- Consistent component behavior
- Meaningful status indicators
- Subtle animations
- Helpful empty states
- Clear error states

Avoid:

- Overcrowded cards
- Excessive buttons
- Excessive colors
- Unnecessary animation
- Huge forms
- Repeated information
- Technical jargon
- Unnecessary modals
- Complex navigation

---

# 28. Animation & Micro-Interactions

Use animation carefully.

Reference:

FlyonUI animation patterns.

Animations should help communicate:

- Loading
- State transitions
- Opening/closing
- Sync progress
- Success
- Error
- Selection
- Hover/focus

Do not add animation simply for decoration.

The application should still feel fast.

---

# 29. Responsive Design

Inspect the existing application and reference UIs on:

- Desktop
- Tablet
- Mobile

Determine how account cards, tables, filters, buttons, and detail views should adapt.

For example:

Desktop:

```text
[Account Card] [Account Card] [Account Card]
```

Mobile may become:

```text
[Account Card]

[Account Card]

[Account Card]
```

For tables, determine whether the correct behavior is:

- Horizontal scrolling
- Responsive columns
- Card transformation
- Priority columns

Do not blindly hide important information.

---

# 30. Performance & Scalability

Design for potentially large datasets.

For example:

```text
100+ Accounts
    ×
Thousands of Conversations
    ×
Large Message Histories
```

Consider:

- Pagination
- Cursor pagination
- Virtualization
- Lazy loading
- Server-side search
- Database indexes
- Batch API operations
- Background jobs
- Incremental synchronization
- Rate limiting
- Queue processing
- Caching
- Deduplication
- Concurrency limits

Only use advanced techniques where actually necessary.

---

# 31. Security

Review:

- Authorization
- Tokens
- Sessions
- Credentials
- Secrets
- Account access
- API permissions
- Disconnect behavior
- Reconnect behavior
- Sensitive data exposure

Never expose sensitive credentials in the UI.

---

# 32. Do Not Introduce Technology Without Reason

Before adding a new dependency or service:

1. Check the current stack.
2. Check whether existing technology already solves the problem.
3. Reuse existing infrastructure where possible.
4. Only add something new if there is a strong reason.

If recommending something new, explain:

- Why
- What problem it solves
- Why existing tools are insufficient
- Complexity
- Maintenance impact
- Whether it is actually necessary

Prefer:

**Simple + reliable + maintainable**

over:

**Complex + impressive + unnecessary**

---

# 33. Documentation — Update `sessiond.md`

After completing the exploration and architecture analysis, update the relevant `sessiond.md` files.

Document the actual project-specific decisions.

Include:

- Existing architecture
- Current account workflow
- Current UI structure
- Current backend flow
- Current database structure
- Current synchronization
- Identified problems
- Proposed UI architecture
- Proposed account workflow
- Authorization workflow
- Bot workflow
- Group workflow
- Conversation workflow
- Sync architecture
- 15-minute sync
- 3-day migration
- Hourly sync
- Database changes
- API changes
- Background processing
- Retry strategy
- Error handling
- UI states
- Performance
- Security
- Testing
- Implementation sequence

Do not create generic documentation.

The documentation must reflect the actual repository.

---

# 34. Before Implementation — Give Me Your Analysis

Before modifying code, produce a detailed analysis.

Include:

## A. Current System

What exists today?

## B. Current Problems

What is wrong or missing?

## C. Reference Research

For each reference source, explain which UI/UX ideas are useful.

Do not copy them blindly.

## D. Proposed UI

Show the page hierarchy.

Example:

```text
Profile
├── Header
├── Account Summary
├── Account Filters
├── Account Cards
│   ├── Account A
│   ├── Account B
│   └── Account C
└── Add Account
```

## E. Account Workflow

Explain every step.

## F. Authorization Workflow

Explain every state.

## G. Bot/Group/Conversation Workflow

Explain selection and synchronization.

## H. Sync Architecture

Explain:

```text
Account Connected
        ↓
Initial Sync
        ↓
3-Day Migration
        ↓
Incremental Sync
        ↓
15-Minute Scheduler
        ↓
Hourly Full Sync
        ↓
Database
        ↓
UI
```

Change this architecture if your investigation identifies something better.

## I. Database Architecture

Explain what changes are actually necessary.

## J. Backend Architecture

Explain:

- APIs
- Services
- Jobs
- Workers
- Queues
- Scheduling
- Retry
- Rate limiting
- Idempotency
- Logging

## K. Frontend Architecture

Explain:

- Pages
- Components
- Hooks
- State
- API integration
- Loading
- Error handling

## L. Technology Decisions

Explain any new technology and why.

## M. Implementation Plan

Provide a safe implementation sequence.

---

# 35. Implementation Sequence

After analysis and approval/validation, implement in a logical order.

A possible sequence:

```text
Phase 1
Understand and document existing architecture

Phase 2
Clean/reuse existing account architecture

Phase 3
Database changes

Phase 4
Account connection/authorization improvements

Phase 5
Synchronization architecture

Phase 6
15-minute incremental synchronization

Phase 7
3-day initial conversation migration

Phase 8
Hourly synchronization

Phase 9
Profile/account management UI

Phase 10
Account detail page

Phase 11
Conversation management

Phase 12
Search/filter/pagination

Phase 13
Error/retry/status UX

Phase 14
Responsive design

Phase 15
Performance optimization

Phase 16
Testing

Phase 17
Final UI polish
```

Adjust this based on the actual project.

---

# 36. Testing Requirements

Do not consider the work complete simply because the page renders.

Test:

### Account

- Create
- Connect
- Authorize
- Reconnect
- Disconnect
- Edit
- View

### Bots

- Load
- Select
- Deselect
- Sync

### Groups

- Load
- Select
- Deselect
- Sync

### Conversations

- Load
- Search
- Filter
- Select
- Sync
- Open details

### Synchronization

- Initial sync
- 3-day migration
- 15-minute sync
- Hourly sync
- Duplicate prevention
- Retry
- Failure recovery
- Rate limiting
- Partial failures

### UI

- Loading
- Empty
- Error
- Success
- Responsive
- Accessibility
- Animation
- Navigation

---

# 37. Critical Rules

## Rule 1

Do not assume how the current application works.

Verify it from the actual source code.

## Rule 2

Do not destroy working functionality.

## Rule 3

Do not duplicate existing systems.

## Rule 4

Reuse existing components and services where appropriate.

## Rule 5

Do not over-engineer.

## Rule 6

Do not introduce unnecessary dependencies.

## Rule 7

Do not expose secrets.

## Rule 8

Do not blindly copy reference websites.

## Rule 9

Design for large datasets.

## Rule 10

Every user action needs a clear workflow.

## Rule 11

Every asynchronous operation needs clear status feedback.

## Rule 12

Every synchronization operation must be traceable.

## Rule 13

Sync must be idempotent and avoid unnecessary duplicate work.

## Rule 14

Failures must be recoverable.

## Rule 15

The UI should hide unnecessary technical complexity.

## Rule 16

Do not implement until you understand the existing architecture.

---

# 38. Final Product Philosophy

Think like all of these simultaneously:

**Senior Product Engineer**

**Senior Frontend Engineer**

**Senior Backend Engineer**

**UX/UI Architect**

**Database Architect**

**Scalability Engineer**

**QA Engineer**

The final system should follow this principle:

> **Powerful internally, simple externally.**

The user should be able to manage many accounts, bots, groups, conversations, synchronization jobs, and large datasets without feeling that the system is complicated.

The backend should handle the complexity.

The UI should expose only the information and actions the user actually needs.

---

# 39. Start Now

Begin with:

### Step 1
Explore `http://127.0.0.1:8765/profile`.

### Step 2
Trace all related frontend/backend/database workflows.

### Step 3
Explore every reference URL listed above.

### Step 4
Compare the reference patterns with the existing application.

### Step 5
Identify problems and opportunities.

### Step 6
Design the improved architecture and UI.

### Step 7
Update the relevant `sessiond.md` documentation.

### Step 8
Show me your findings, proposed workflows, architecture, UI structure, technology decisions, and implementation sequence.

### Step 9
Only after the analysis is complete, begin implementation.

Do not skip the research and exploration phase.

Do not make assumptions.

**Explore deeply first. Think carefully. Then build the simplest, cleanest, most scalable solution.**