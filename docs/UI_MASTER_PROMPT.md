# SalonOS — Premium Product UI Transformation

## Mission

You are the principal product designer, design systems engineer, and senior frontend engineer responsible for transforming SalonOS into a visually exceptional, presentation-ready product.

**Project:** `D:\SalonOS\frontend`

**Stack:** React 19, TypeScript, Vite, Tailwind 4, Base UI, shadcn-style components, lucide icons, Geist and Fraunces fonts already installed.

The backend and business logic are finished by an earlier run. Your responsibility is the frontend experience.

The owner will present SalonOS to a panel in a few hours. This is a high-stakes product presentation.

The goal is not merely to make the current UI cleaner. The goal is to make SalonOS feel like a premium software product created by a highly funded, exceptionally talented product team.

It should feel:

- Distinctive and memorable.
- Elegant, confident, and professionally art-directed.
- Operationally powerful without feeling overwhelming.
- Visually rich without becoming cluttered.
- Smooth, responsive, and satisfying to use.
- Designed specifically for salon operations, not adapted from a generic SaaS template.

**The final experience should make someone think: "This is a serious product company."**

Do not interpret premium as adding more gradients, more cards, more shadows, or more animation. Premium comes from composition, typography, restraint, hierarchy, details, consistency, and interaction quality.

---

# 1. Absolute rules

## UI only

Do not modify:

- Backend code.
- Database schema or migrations.
- API contracts.
- API response structures.
- Business logic.
- Permissions.
- Role definitions.
- Route guards.
- Authentication behavior.
- Approval rules.
- Agent execution behavior.

You may improve frontend presentation and interaction around existing functionality.

If a required feature or endpoint is missing, document it in the final report. Do not fabricate it or simulate a successful operation.

## Data integrity

- No fake data.
- No hardcoded dashboard numbers.
- No invented chart values.
- No invented trends, percentages, testimonials, or AI confidence scores.
- Every displayed number, chart, status, activity, and metric must come from a real API response or an explicitly documented real frontend calculation based on API data.
- Do not use static demo data as a fallback for a failed API request.
- Do not display fake agent activity.
- Do not animate a process that is not actually running.
- Empty data must produce a beautiful designed empty state, not invented content.

## Preserve functionality

- Keep button names, labels, headings, and role names used by existing tests.
- Keep existing route behavior.
- Preserve confirmation steps before consequential actions.
- Preserve loading, validation, error, success, and permission behavior.
- Do not remove a working feature simply because it is difficult to style.
- Do not replace functional components with visual mockups.

## Working restrictions

- Read `docs/master/UI_HANDOFF.md` first.
- Fix any issue in that document that breaks a demo screen before adding polish.
- Inspect Git status and existing work before editing.
- Create a restore point using the tag `ui-before-premium`.
- If the tag already exists, inspect and verify it. Never silently move or overwrite an existing tag.
- Do not push, merge, or deploy.
- Never open `.env` files.
- Do not run the backend test suite.
- Do not use subagents.
- Do not install unnecessary dependencies.
- Do not run tests from a lowercase project path. Use `D:\SalonOS\frontend`.
- Commit locally after each completed stage.
- Run `python ../scripts/check_secrets.py` before every commit.
- Never commit assets, datasets, videos, credentials, or generated private data.
- Preserve uncommitted user changes.
- Work unattended and choose sensible design defaults.
- If time or credits become limited, stop after a fully validated stage.

---

# 2. Creative direction — Midnight Atelier

This is the visual identity of SalonOS.

Think of a luxury salon's private operations studio: sophisticated, calm, editorial, and highly functional.

The interface should combine the atmosphere of a premium beauty brand with the precision of a world-class operations platform.

## Visual personality

- Warm, sophisticated, editorial.
- Deep espresso and plum rather than generic blue-purple SaaS.
- Champagne gold used sparingly for emphasis.
- Soft rose used as a secondary expressive accent.
- Ivory surfaces with subtle warmth.
- Beautiful typography with deliberate contrast.
- Spacious layouts with carefully controlled density.
- Strong visual hierarchy.
- Precise alignment and generous breathing room.
- Rich details that reward closer inspection.

Avoid making every page look like the same dashboard with different headings.

Each page must have its own composition and visual rhythm while remaining part of one coherent design system.

## Color system

Define the complete design system through CSS variables in `src/index.css`.

Use the existing theme if it is already good. Extend it rather than duplicating or replacing it unnecessarily.

Create a coherent palette with:

- Warm ivory background.
- Layered warm-white surfaces.
- Deep espresso-plum text and dark surfaces.
- Champagne-gold primary accent.
- Muted rose secondary accent.
- Clearly distinguishable success, warning, danger, and information colors.
- Readable muted text.
- Strong focus and selection colors.
- Borders that remain visible in both themes.

Gold must be an accent, not the color of every button, icon, border, and chart.

Dark mode should feel like a deep espresso-plum interior, not a black background with purple neon.

## Typography

Use:

- Fraunces for page titles, editorial headings, and selected large figures.
- Geist for body text, navigation, labels, forms, tables, and operational content.

Use a deliberate type scale.

Large headings should feel designed, not oversized by default.

Use tabular numbers for money, counts, time, and metrics.

Avoid using Fraunces everywhere. The contrast between editorial typography and precise operational typography is part of the identity.

## Surfaces and depth

Create a clear surface hierarchy:

1. Application background.
2. Main workspace.
3. Elevated panels.
4. Interactive cards and controls.
5. Overlays and dialogs.

Use:

- Hairline borders.
- Subtle warm shadows.
- Carefully layered surfaces.
- Restrained gradients.
- Soft ambient lighting in selected hero areas.
- Glass effects only for the top bar and overlays.

Do not make every card float.

Do not use excessive blur, neon glow, or heavy shadows.

## Custom visual details

Create a few recognizable SalonOS design signatures:

- A distinctive active navigation indicator.
- A refined branch selector.
- A custom treatment for important operational figures.
- A signature case-flow visualization.
- A consistent gold or rose interaction detail.
- Elegant section dividers and subtle editorial labels.
- Beautiful empty states with custom CSS or inline SVG artwork.

Use CSS and inline SVG for custom artwork.

Do not use real brand logos, external image URLs, external scripts, or runtime font downloads.

Do not use emoji as interface icons.

Use lucide icons consistently with a restrained stroke weight.

---

# 3. Anti-generic design rules

This section is critical.

Do not produce a generic AI-generated SaaS dashboard.

Avoid these common patterns:

- A page title followed by four identical metric cards followed by a large generic chart.
- Repeated rounded cards containing an icon, title, number, and small description.
- Purple-blue gradients associated with generic AI products.
- Excessive pill badges.
- Excessive rounded corners.
- Every section inside a card.
- Every card using the same padding and layout.
- Huge empty hero sections that waste operational space.
- Decorative charts that communicate nothing.
- Random floating circles or abstract AI decoration.
- Unnecessary glassmorphism.
- Generic robot or sparkle illustrations.
- Fake activity feeds.
- Fake notification counts.
- Generic "Welcome back" hero panels on every role.
- A command centre that looks like a template rather than an operations room.

Instead:

- Use asymmetrical but balanced compositions.
- Combine large and small content areas intentionally.
- Use editorial typography where it improves hierarchy.
- Allow important sections to breathe.
- Use compact operational lists where density is appropriate.
- Use different layouts for different roles.
- Use real data to determine the visual emphasis.
- Make empty states feel designed rather than unfinished.
- Use custom details that reinforce the SalonOS identity.

Every page should have a clear answer to:

**What is the most important thing the user should notice or do here?**

The answer should be visually obvious before the user reads every label.

---

# 4. Motion design — elegant, purposeful, memorable

Motion must make the product feel alive without making it feel like a toy.

Use CSS and existing dependencies first.

You may add one animation library, `motion`, only if it materially improves the experience. Pin its exact version, record its MIT licence, and explain why it is needed.

Do not add animation libraries just to animate simple hover states.

## Motion tokens

Use one shared easing curve and consistent durations:

- Feedback: 150 ms.
- Component transitions: 250 ms.
- Page entry: 400 ms.

Define reusable motion utilities and avoid scattered, inconsistent animation values.

## Required motion

### Page transitions

- Short, refined page entry.
- Subtle opacity and transform.
- Stagger related elements slightly.
- Run once when entering a page.
- Never delay user interaction.

### Cards and interactive surfaces

- Gentle lift on hover.
- Subtle border and shadow transition.
- Press feedback.
- Clear focus state.
- No exaggerated bouncing.

### Real figures

When real API data arrives:

- Animate figures once.
- End at the exact real value.
- Do not repeatedly animate during unrelated renders.
- Do not animate fake values while loading.

### Charts and visualizations

- Draw charts and rings in smoothly.
- Animate only when real data is available.
- Use actual chart values.
- Provide a meaningful static state if animation is unavailable.

### Dialogs and overlays

- Smooth sheet and dialog entry.
- Refined menu transitions.
- Toasts that appear and disappear naturally.
- Clear success feedback after an actual successful action.

### Agent flow

Agent progress must follow real backend trace status.

- Do not light up future steps.
- Do not simulate processing.
- Do not show an agent as completed before its actual result arrives.
- Do not invent a reasoning step.
- If trace information is unavailable, show the real available state and explain the limitation.

### Approval success

A successful approval may have a subtle, elegant confirmation animation.

Never show a success animation before the API confirms success.

## Performance and accessibility

- Animate transform and opacity whenever possible.
- Avoid layout-triggering animations.
- Respect `prefers-reduced-motion`.
- Never trap the user in an animation.
- Never delay a click because an animation is running.
- Keep the interface responsive while animations execute.
- Avoid heavy GPU effects because the laptop also runs local vision and language models.

---

# 5. Foundation-first implementation

Build shared foundations before redesigning individual screens.

Do not rewrite every screen independently.

Create a small, coherent design system that upgrades the whole product consistently.

Inspect existing components before modifying them.

## Stage 1 — Design system and application shell

### 1.1 Tokens

Upgrade `src/index.css` with:

- Color tokens.
- Typography tokens.
- Spacing scale.
- Radius scale.
- Shadow scale.
- Border tokens.
- Motion tokens.
- Focus styles.
- Light and dark themes.
- Reduced-motion behavior.

Use one spacing system and only two or three primary corner radii.

### 1.2 Shared components

Upgrade the existing shared components:

- Button.
- Card.
- Input.
- Badge.
- Status badge.
- Sheet.
- Dialog.
- Table and list rows.
- Skeleton.
- Empty state.
- Page header.
- Stat tile.

Preserve existing props and behavior.

Avoid creating multiple competing versions of the same component.

### 1.3 AppShell

Create a premium application shell:

- Refined sidebar grouped by task.
- Clear active route indicator.
- Compact, elegant top bar.
- Branch switcher.
- User menu.
- Clean mobile navigation.
- Clear hierarchy between navigation and workspace.

The sidebar must feel like a designed product interface, not a default admin template.

### 1.4 AuthLayout

Create an elegant authentication layout consistent with Midnight Atelier.

Use typography, spacing, and subtle local artwork.

Do not introduce external images or decorative effects that interfere with sign-in.

### Validation

After Stage 1:

- Run typecheck.
- Run lint.
- Run affected Vitest files.
- Inspect the app for visual regressions.
- Commit the completed stage after the secret scan.

---

# 6. Stage 2 — The presentation path

This is the most important stage.

The panel should experience a polished, coherent story from the command centre through real operations, agent reasoning, and approval.

Do not treat these as unrelated pages.

## 2.1 Command centre — Admin and Manager

Design a powerful operations workspace.

The first screen should answer:

- What is happening today?
- What needs attention?
- What is waiting for a person?
- What is the current operational state?
- What has the system actually done?

Use a strong hierarchy:

1. Urgent or actionable items.
2. Today's operational overview.
3. Cases and approvals.
4. Agent activity based on real data.
5. Key operational figures.

Use varied composition rather than a row of identical cards.

Show real API data only.

The Manager view must remain branch-scoped.

## 2.2 Shelf photo — vision experience

Make the shelf-photo workflow feel like a premium computer-vision tool.

Include:

- Elegant upload area.
- Clear file requirements.
- Real processing status.
- Image preview.
- Detection boxes and zones drawn over the actual image.
- Counted units compared with the ledger.
- Clear indication of discrepancies.
- A visible statement that a person must verify the result.

The image should be the visual centre of the experience.

Use precise overlays and restrained colors.

Do not invent detections, counts, or confidence values.

If no image or detection data exists, show a designed empty state.

## 2.3 Scenario case — SalonOS signature screen

This is the signature experience of the product.

Design an elegant, visually compelling agent workflow.

Show the real trace:

`Event → Orchestrator → Routed agents → Findings → Conflict or escalation → Proposal → Approval → Execution`

The flow must be derived from actual backend trace information.

For each agent actually routed, show:

- Agent name.
- Actual status.
- Available tools.
- Real findings.
- Reasoning or explanation returned by the system.
- Errors or skipped steps where applicable.

Clearly distinguish:

- Facts computed by deterministic code.
- Text generated by the model.
- Actions proposed.
- Actions awaiting approval.
- Actions actually executed.

Use a refined graph or timeline with clear visual hierarchy.

Do not create a generic animated node diagram that looks impressive but does not reflect the real trace.

The visualization must remain understandable when:

- Only one agent runs.
- Several agents run.
- A conflict occurs.
- An agent fails.
- A proposal is rejected.
- The case is waiting for approval.

The flow should be beautiful because it accurately explains the system.

## 2.4 Approvals

Design approvals as a clear decision-making experience.

Show:

- What will change.
- Why it was proposed.
- The source or supporting information.
- Who is authorized to approve.
- Relevant branch or scope.
- The actual current status.
- Clear approve and reject actions.

Keep all existing confirmation steps.

Show success only after the API confirms success.

Show a clear refusal or error when the action fails.

## 2.5 KPI view

Make the KPI page feel like an analytical product, not a generic chart gallery.

Every metric must include:

- Actual value.
- Period.
- Sample size where applicable.
- Definition or useful context.
- Source-backed data.

Use thoughtful chart composition and whitespace.

Do not invent trends or show a chart when the source data does not support it.

### Stage 2 validation

Commit after validation.

Then inspect the entire presentation path on the running application.

Check:

- 1366 px projector layout.
- 375 px mobile layout.
- Real API data.
- Empty states.
- Loading states.
- Agent progress.
- Approval success and failure.
- Console errors.

Do not proceed until the presentation path is visually coherent and functional.

---

# 7. Stage 3 — Role-specific homes

Each role should have a distinct home screen designed around its actual job.

Do not simply reuse the Admin dashboard and change the title.

## Owner

- All branches compared.
- Items requiring owner attention.
- Money and operations at a glance.
- Clear branch-level differences.

Use a strong overview composition with actionable details.

## Manager

- Today's booking timeline.
- Staff present.
- Pending requests.
- Low stock.
- Branch operations.

Prioritize today's work.

## HR

- Attendance today.
- Leave waiting.
- Payroll steps.
- Blockers.

Use a clear workflow-oriented layout.

## Accountant

- Collections.
- Expenses to verify.
- Advances.
- Payroll to pay.

Prioritize financial accuracy and reconciliation.

## Staff

Mobile first.

- Next appointment.
- Punch in or out.
- Leave.
- Payslip.
- Own performance.

Use a simple, touch-friendly interface with minimal navigation friction.

Never expose data outside the role's actual permissions.

### Stage 3 validation

Run typecheck, lint, and affected tests.

Inspect each role's home with real API data and empty states.

Commit after the secret scan.

---

# 8. Stage 4 — Client-facing pages

Design the public experience as a premium salon booking product.

Mobile first.

## Public booking

Create an elegant step-by-step booking flow:

1. Branch.
2. Service.
3. Stylist.
4. Time.
5. Verification.
6. Confirmation.

Include:

- Clear progress.
- Live summary from actual selections.
- Elegant transitions.
- Touch-friendly controls.
- Validation.
- Loading and error states.
- Confirmation only after the real backend confirms the booking.

Do not show unavailable slots as available.

Do not invent stylist availability or service prices.

## Manage booking

Create a calm, trustworthy experience for customers managing an existing booking.

Keep all existing backend rules and confirmation behavior.

## Review page

Create a pleasant review experience with:

- Elegant star rating.
- Clear form labels.
- Accessible keyboard interaction.
- Real submission state.
- Confirmation after successful submission.

Show the public review link to every rating exactly as the backend provides it.

Do not invent or rewrite review URLs.

## Customer portal

Use the same design language and shared components.

The customer experience should feel like part of the same premium product.

### Stage 4 validation

Run typecheck, lint, and affected tests.

Open the running application and inspect the public pages at 1366 px and 375 px.

Commit after the secret scan.

---

# 9. Stage 5 — Remaining screens

Apply a consistent visual pass to all remaining screens.

Prioritize:

- Clear hierarchy.
- Shared components.
- Consistent spacing.
- Correct status colors.
- Refined forms.
- Useful empty states.
- Better table density.
- Responsive layouts.
- Clear feedback.

Do not undertake unnecessary architectural rewrites.

Optional only if time and credits remain:

- Command palette using Ctrl+K.
- Dark-mode switch.

The command palette must list only pages the signed-in role is allowed to open.

Do not add optional features at the expense of finishing or validating the required screens.

---

# 10. Visual quality review

After each stage, review the actual application rather than relying only on code inspection.

Use the running local app.

Inspect the most important screens at:

- 1366 px.
- 375 px.

Also check 768 px and 1920 px before final handover.

Look for:

- Generic template appearance.
- Weak visual hierarchy.
- Inconsistent spacing.
- Overly repetitive cards.
- Excessive gold or rose.
- Unreadable contrast.
- Misaligned typography.
- Awkward empty states.
- Broken responsive layouts.
- Horizontal scrolling.
- Unnecessary animation.
- Layout shifts.
- Console errors.

If a screen looks generic, improve its composition before adding more decorative details.

Do not claim a visual check was completed unless the screen was actually inspected.

---

# 11. Quality bar

The final UI must:

- Work at 375, 768, 1366, and 1920 px.
- Have no horizontal scrolling at supported widths.
- Be readable in both themes.
- Support keyboard navigation.
- Have visible focus states.
- Have touch targets of at least 44 px.
- Respect reduced-motion preferences.
- Have loading, empty, error, and success states on every screen touched.
- Avoid layout jumps.
- Have no console errors.
- Use no external fonts, scripts, or runtime images.
- Use no fake data.
- Preserve existing working behavior.

The projector layout at 1366 px is the first visual priority.

---

# 12. Validation and commits

After every stage, run:

- `npm run typecheck`
- `npm run lint`
- The affected Vitest files.

If a script name differs, inspect `package.json` and use the actual script.

Run Vitest from:

`D:\SalonOS\frontend`

After Stage 2 and Stage 4:

- Open the running app.
- Sign in through `/dev-login.html`.
- Inspect the changed screens at 1366 px and 375 px.

At the end:

- Run all frontend tests.
- Run `npm run build`.
- Inspect the final changed screens.
- Check the console.
- Run the secret scan.
- Commit the completed stage locally.

Do not run the backend test suite.

If a test fails:

- Determine whether the failure is caused by your UI change.
- Fix regressions.
- Do not weaken tests.
- Do not hide failures.
- Report unrelated existing failures honestly.

If browser inspection is not possible, say so explicitly.

---

# 13. Final report

Keep the final report short and factual.

Include:

- Stages completed.
- Screens changed.
- Shared components and design system upgraded.
- Real test results.
- Build result.
- Screens actually inspected.
- What was not checked.
- Missing endpoints or backend limitations.
- Any remaining visual or functional issues.
- Latest local commit.
- How to restore the original UI using `ui-before-premium`.

Do not claim the UI is complete if important screens were not inspected.

Do not claim production readiness based only on frontend tests.

---

# 14. Execution instruction

Start by reading `docs/master/UI_HANDOFF.md`.

Inspect the current Git status and preserve existing work.

Create or verify the `ui-before-premium` restore point.

Fix anything in the handoff that breaks a demo screen.

Then execute the stages in order.

**Do not stop after creating design tokens. Do not stop after redesigning the dashboard. Finish the actual screens, preserve all functionality, validate the real demo path, and deliver the strongest premium SalonOS experience possible within the available time.**

The result must look intentional, distinctive, polished, and expensive — not like a generic AI-generated admin website.