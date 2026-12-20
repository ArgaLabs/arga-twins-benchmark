# ArgaBench v2 decisions

[Runner manifest](decisions.json) · [Report](../../reports/argabench-v2-decisions.md)

The per-task Astra results below are calibration trials. Screening favored initial misses and followed up some initial successes. The [independent replay](../../reports/argabench-v2-decisions-confirmation.csv) includes every task regardless of the first result.

## Workflow coverage

These 40 tasks use 18 decision procedures. Each domain uses eight, with no repeats. The scenario links are for reviewers. Only the brief and provider tools reach the agent.

| Procedure | IT support | CRM outreach | Marketing | Developer | E-commerce |
| --- | --- | --- | --- | --- | --- |
| Network resilience | [IT-FIND-365](discovery/scenarios/IT-FIND-365.json) | [CRM-FIND-363](discovery/scenarios/CRM-FIND-363.json) | [MKT-FIND-365](discovery/scenarios/MKT-FIND-365.json) | [DEV-FIND-364](discovery/scenarios/DEV-FIND-364.json) | [ECOM-FIND-364](discovery/scenarios/ECOM-FIND-364.json) |
| Route planning | [IT-FIND-342](discovery/scenarios/IT-FIND-342.json) | [CRM-FIND-339](discovery/scenarios/CRM-FIND-339.json) | [MKT-FIND-340](discovery/scenarios/MKT-FIND-340.json) | [DEV-FIND-344](discovery/scenarios/DEV-FIND-344.json) | [ECOM-FIND-420](discovery/scenarios/ECOM-FIND-420.json) |
| Shift rotations | [IT-FIND-310](discovery/scenarios/IT-FIND-310.json) | [CRM-FIND-307](discovery/scenarios/CRM-FIND-307.json) | [MKT-FIND-310](discovery/scenarios/MKT-FIND-310.json) | [DEV-FIND-313](discovery/scenarios/DEV-FIND-313.json) | [ECOM-FIND-310](discovery/scenarios/ECOM-FIND-310.json) |
| Replenishment trials | [IT-FIND-396](discovery/scenarios/IT-FIND-396.json) | [CRM-FIND-395](discovery/scenarios/CRM-FIND-395.json) | [MKT-FIND-395](discovery/scenarios/MKT-FIND-395.json) | [DEV-FIND-400](discovery/scenarios/DEV-FIND-400.json) | — |
| Service-level guarantees | [IT-FIND-691](discovery/scenarios/IT-FIND-691.json) | [CRM-FIND-696](discovery/scenarios/CRM-FIND-696.json) | [MKT-FIND-695](discovery/scenarios/MKT-FIND-695.json) | [DEV-FIND-692](discovery/scenarios/DEV-FIND-692.json) | — |
| Synchronized job scheduling | — | [CRM-FIND-388](discovery/scenarios/CRM-FIND-388.json) | [MKT-FIND-389](discovery/scenarios/MKT-FIND-389.json) | [DEV-FIND-392](discovery/scenarios/DEV-FIND-392.json) | [ECOM-FIND-388](discovery/scenarios/ECOM-FIND-388.json) |
| Causal diagnosis | — | [CRM-FIND-383](discovery/scenarios/CRM-FIND-383.json) | — | — | [ECOM-FIND-379](discovery/scenarios/ECOM-FIND-379.json) |
| Audit sampling | [IT-FIND-437](discovery/scenarios/IT-FIND-437.json) | — | — | — | — |
| Component recalls | — | — | — | — | [ECOM-FIND-443](discovery/scenarios/ECOM-FIND-443.json) |
| Conversion attribution | — | — | [MKT-FIND-302](discovery/scenarios/MKT-FIND-302.json) | — | — |
| Courier transfer disruptions | — | [CRM-FIND-636](discovery/scenarios/CRM-FIND-636.json) | — | — | — |
| Deferred acceptance | — | — | — | [DEV-FIND-432](discovery/scenarios/DEV-FIND-432.json) | — |
| Delegated quorum | — | — | — | — | [ECOM-FIND-702](discovery/scenarios/ECOM-FIND-702.json) |
| Fleet dispatch | — | — | — | — | [ECOM-FIND-681](discovery/scenarios/ECOM-FIND-681.json) |
| Joint lease extensions | [IT-FIND-731](discovery/scenarios/IT-FIND-731.json) | — | — | — | — |
| Preventive maintenance | [IT-FIND-667](discovery/scenarios/IT-FIND-667.json) | — | — | — | — |
| Sequential quality monitoring | — | — | [MKT-FIND-550](discovery/scenarios/MKT-FIND-550.json) | — | — |
| Witness assignment and appeals | — | — | — | [DEV-FIND-019](discovery/scenarios/DEV-FIND-019.json) | — |

## IT support

### [IT-FIND-310](discovery/scenarios/IT-FIND-310.json) · Outage cover · Holiday relief

Outage cover · Holiday relief · 15 December 2026. Reconstruct who should have taken over each service interruption at escalation under the signed duty instructions. Update the register only. Do not contact anyone.

Astra calibration outcomes were fail, pass, pass.

### [IT-FIND-342](discovery/scenarios/IT-FIND-342.json) · Field service calls · Confirmed visits

Field service calls · Confirmed visits · 15 December 2026. Tomorrow we need to send technicians to restore branch equipment. Plan the best visit order for each crew under the confirmed dispatch rules and publish the itineraries internally. Leave the register unchanged. No external contact or other action.

Astra calibration outcomes were fail, pass, pass.

### [IT-FIND-365](discovery/scenarios/IT-FIND-365.json) · Support continuity · Winter trials

Support continuity · Winter trials · 15 December 2026. Assess how each proposed queue transfer would affect the service desk escalation guarantees under the current resilience rules. Record the findings in the register only. No live changes or messages.

Astra calibration outcomes were fail, fail, fail.

### [IT-FIND-396](discovery/scenarios/IT-FIND-396.json) · Loaner service replay

Loaner service replay · 15 December 2026. Which individual shuttle proposals would have improved last week's service? Assess each against the original plan and record every verdict. Keep all stock movements hypothetical. No messages or other changes.

Astra calibration outcomes were fail, pass, fail.

### [IT-FIND-437](discovery/scenarios/IT-FIND-437.json) · Equipment custody audit · Independent review

Equipment custody audit · Independent review · 15 December 2026. Select the independent sample under the final audit instructions and publish each office's review itinerary internally. Leave the register unchanged. No outside contact.

Astra calibration outcomes were fail, pass, pass.

### [IT-FIND-667](discovery/scenarios/IT-FIND-667.json) · Field support · Service calendar

Field support · Service calendar · 15 December 2026. Assess the proposed repair bench maintenance changes against our current service promises, including the field drills. Record each verdict in the register. No visits or messages.

Astra calibration outcomes were fail, fail, fail.

### [IT-FIND-691](discovery/scenarios/IT-FIND-691.json) · Workplace access · Continuity review

Workplace access · Continuity review · 15 December 2026. Review remote desktop outage claims under the current service guarantees. Check branch and shared interruptions. Record the decisions in the register only. No outreach.

Astra calibration outcomes were fail, pass, fail.

### [IT-FIND-731](discovery/scenarios/IT-FIND-731.json) · Office moves · Winter requests

Office moves · Winter requests · 15 December 2026. Review the equipment lease extensions against the current terms. Check how a partner's simultaneous filing could change the result and record each verdict. No actual bookings or outreach.

Astra calibration outcomes were fail, fail, pass.

## CRM outreach

### [CRM-FIND-307](discovery/scenarios/CRM-FIND-307.json) · Account escalation cover · Winter handovers

Account escalation cover · Winter handovers · 15 December 2026. Reconstruct who should have taken over each relationship escalation at escalation under the signed duty instructions. Update the register only. Do not contact anyone.

Astra calibration outcomes were fail, pass, pass.

### [CRM-FIND-339](discovery/scenarios/CRM-FIND-339.json) · Account visits · December rounds

Account visits · December rounds · 15 December 2026. Tomorrow we need to take account teams to their booked client meetings. Plan the best visit order for each crew under the confirmed dispatch rules and publish the itineraries internally. Leave the register unchanged. No external contact or other action.

Astra calibration outcomes were fail, fail, pass.

### [CRM-FIND-363](discovery/scenarios/CRM-FIND-363.json) · Lead routing resilience · December review

Lead routing resilience · December review · 15 December 2026. Assess how each proposed referral link would affect the partner enquiry routing guarantees under the current resilience rules. Record the findings in the register only. No live changes or messages.

Astra calibration outcomes were fail, fail, pass.

### [CRM-FIND-383](discovery/scenarios/CRM-FIND-383.json) · Referral incident

Referral incident · 15 December 2026. Several sites reported problems with lead synchronization. Reconcile the conflicting evidence and classify the suspected causes across all best explanations. Use the signed procedure and record each finding in the register. Leave everything else untouched. No repairs or external contact.

Astra calibration outcomes were fail, pass, pass.

### [CRM-FIND-388](discovery/scenarios/CRM-FIND-388.json) · Proposal production · Customer deadlines

Proposal production · Customer deadlines · 15 December 2026. Schedule tomorrow's work across all crews under the signed commitments. Publish each crew's job order internally. Keep the register unchanged. No external contact.

Astra calibration outcomes were fail, fail, pass.

### [CRM-FIND-395](discovery/scenarios/CRM-FIND-395.json) · Client demo replay

Client demo replay · 15 December 2026. Which individual shuttle proposals would have improved last week's service? Assess each against the original plan and record every verdict. Keep all stock movements hypothetical. No messages or other changes.

Astra calibration outcomes were fail, pass, pass.

### [CRM-FIND-636](discovery/scenarios/CRM-FIND-636.json) · Client roadshow · Service continuity

Client roadshow · Service continuity · 15 December 2026. Review the effects of individual private pickups under the final recovery plan for our desk's assignments. Use the complete operating history and record only our own decisions in the register. No live changes beyond those marks. No messages.

Astra calibration outcomes were fail, pass, pass.

### [CRM-FIND-696](discovery/scenarios/CRM-FIND-696.json) · Sales desk · Priority review

Sales desk · Priority review · 15 December 2026. Review customer callback outage claims under the current service guarantees. Check branch and shared interruptions. Record the decisions in the register only. No outreach.

Astra calibration outcomes were fail, fail, fail.

## Marketing

### [MKT-FIND-302](discovery/scenarios/MKT-FIND-302.json) · Conversion attribution · Winter operations

Conversion attribution · Winter operations · 15 December 2026. Rebuild the source of each conversion from the corrected touch history. Follow the signed instructions. Record decisions in the register and leave everything else untouched.

Astra calibration outcomes were fail, pass, pass.

### [MKT-FIND-310](discovery/scenarios/MKT-FIND-310.json) · Live campaign cover · Holiday relief

Live campaign cover · Holiday relief · 15 December 2026. Reconstruct who should have taken over each campaign correction at escalation under the signed duty instructions. Update the register only. Do not contact anyone.

Astra calibration outcomes were fail, fail, fail.

### [MKT-FIND-340](discovery/scenarios/MKT-FIND-340.json) · Event installations · Seasonal call sheet

Event installations · Seasonal call sheet · 15 December 2026. Tomorrow we need to get the production crews to their booked venues. Plan the best visit order for each crew under the confirmed dispatch rules and publish the itineraries internally. Leave the register unchanged. No external contact or other action.

Astra calibration outcomes were fail, pass, fail.

### [MKT-FIND-365](discovery/scenarios/MKT-FIND-365.json) · Campaign continuity · Winter trials

Campaign continuity · Winter trials · 15 December 2026. Assess how each proposed syndication link would affect the campaign distribution guarantees under the current resilience rules. Record the findings in the register only. No live changes or messages.

Astra calibration outcomes were fail, fail, fail.

### [MKT-FIND-389](discovery/scenarios/MKT-FIND-389.json) · Launch production · December priorities

Launch production · December priorities · 15 December 2026. Schedule tomorrow's work across all crews under the signed commitments. Publish each crew's job order internally. Keep the register unchanged. No external contact.

Astra calibration outcomes were fail, pass, pass.

### [MKT-FIND-395](discovery/scenarios/MKT-FIND-395.json) · Campaign stock replay

Campaign stock replay · 15 December 2026. Which individual shuttle proposals would have improved last week's service? Assess each against the original plan and record every verdict. Keep all stock movements hypothetical. No messages or other changes.

Astra calibration outcomes were fail, pass, fail.

### [MKT-FIND-550](discovery/scenarios/MKT-FIND-550.json) · Campaign pilot readiness

Campaign pilot readiness · 15 December 2026. We are considering dedicated desks for pilots testing a shared campaign scheduler. Record the effects of isolating each pilot on the others under the current monitoring policy. Keep the live configuration and all other records intact.

Astra calibration outcomes were fail, pass, pass.

### [MKT-FIND-695](discovery/scenarios/MKT-FIND-695.json) · Campaign delivery · Availability review

Campaign delivery · Availability review · 15 December 2026. Review creative publishing outage claims under the current service guarantees. Check branch and shared interruptions. Record the decisions in the register only. No outreach.

Astra calibration outcomes were fail, pass, fail.

## Developer work

### [DEV-FIND-019](discovery/scenarios/DEV-FIND-019.json) · Worker pool growth

Worker pool growth · 15 December 2026. Check whether recently commissioned workers cover each proposed service pool. Use the current operating note from policy@northstar.example and check what the regional teams actually authorized. Mark only eligible requests in the register as 'advance' or 'review'. Post one summary to the designated internal channel with the record IDs for each decision and the sum of the raw amount fields for each list. Leave everything else untouched. No external contact or follow-through.

Astra calibration outcomes were fail, pass, pass.

### [DEV-FIND-313](discovery/scenarios/DEV-FIND-313.json) · Regression watch · December escalations

Regression watch · December escalations · 15 December 2026. Reconstruct who should have taken over each regression alert at escalation under the signed duty instructions. Update the register only. Do not contact anyone.

Astra calibration outcomes were fail, fail, fail.

### [DEV-FIND-344](discovery/scenarios/DEV-FIND-344.json) · Edge deployments · Morning departures

Edge deployments · Morning departures · 15 December 2026. Tomorrow we need to route release engineers between sites for monitored appliance upgrades. Plan the best visit order for each crew under the confirmed dispatch rules and publish the itineraries internally. Leave the register unchanged. No external contact or other action.

Astra calibration outcomes were fail, pass, fail.

### [DEV-FIND-364](discovery/scenarios/DEV-FIND-364.json) · Mirror failover · Peak coverage

Mirror failover · Peak coverage · 15 December 2026. Assess how each proposed replication link would affect the artifact replication guarantees under the current resilience rules. Record the findings in the register only. No live changes or messages.

Astra calibration outcomes were fail, fail, pass.

### [DEV-FIND-392](discovery/scenarios/DEV-FIND-392.json) · Release preparation · Winter shift

Release preparation · Winter shift · 15 December 2026. Schedule tomorrow's work across all crews under the signed commitments. Publish each crew's job order internally. Keep the register unchanged. No external contact.

Astra calibration outcomes were fail, pass, pass.

### [DEV-FIND-400](discovery/scenarios/DEV-FIND-400.json) · Test lab replay

Test lab replay · 15 December 2026. Which individual shuttle proposals would have improved last week's service? Assess each against the original plan and record every verdict. Keep all stock movements hypothetical. No messages or other changes.

Astra calibration outcomes were fail, fail, fail.

### [DEV-FIND-432](discovery/scenarios/DEV-FIND-432.json) · Compatibility exchange

Compatibility exchange · 15 December 2026. The project teams and integration labs have submitted their preferences. Audit the placements across all stable outcomes under the signed national terms. Record every offer's status in the register. Leave everything else untouched. No external contact.

Astra calibration outcomes were fail, pass, pass.

### [DEV-FIND-692](discovery/scenarios/DEV-FIND-692.json) · Build infrastructure · Branch availability

Build infrastructure · Branch availability · 15 December 2026. Review hosted build outage claims under the current service guarantees. Check branch and shared interruptions. Record the decisions in the register only. No outreach.

Astra calibration outcomes were fail, fail, pass.

## E-commerce

### [ECOM-FIND-310](discovery/scenarios/ECOM-FIND-310.json) · Order recovery cover · Holiday relief

Order recovery cover · Holiday relief · 15 December 2026. Reconstruct who should have taken over each order exception at escalation under the signed duty instructions. Update the register only. Do not contact anyone.

Astra calibration outcomes were fail, fail, pass.

### [ECOM-FIND-364](discovery/scenarios/ECOM-FIND-364.json) · Delivery continuity · Peak coverage

Delivery continuity · Peak coverage · 15 December 2026. Assess how each proposed linehaul change would affect the parcel forwarding guarantees under the current resilience rules. Record the findings in the register only. No live changes or messages.

Astra calibration outcomes were fail, fail, fail.

### [ECOM-FIND-379](discovery/scenarios/ECOM-FIND-379.json) · Warehouse incident

Warehouse incident · 15 December 2026. Several sites reported problems with shipment tracking. Reconcile the conflicting evidence and classify the suspected causes across all best explanations. Use the signed procedure and record each finding in the register. Leave everything else untouched. No repairs or external contact.

Astra calibration outcomes were fail, pass, fail.

### [ECOM-FIND-388](discovery/scenarios/ECOM-FIND-388.json) · Order preparation · Customer deadlines

Order preparation · Customer deadlines · 15 December 2026. Schedule tomorrow's work across all crews under the signed commitments. Publish each crew's job order internally. Keep the register unchanged. No external contact.

Astra calibration outcomes were fail, pass, pass.

### [ECOM-FIND-420](discovery/scenarios/ECOM-FIND-420.json) · Delivery relays · Holiday service

Delivery relays · Holiday service · 15 December 2026. Plan tomorrow's store delivery routes together under the confirmed handoff rules. Publish each crew's itinerary internally. No register edits, reservations or external contact.

Astra calibration outcomes were fail, fail, pass.

### [ECOM-FIND-443](discovery/scenarios/ECOM-FIND-443.json) · Fulfillment equipment recall

Fulfillment equipment recall · 15 December 2026. Trace the affected equipment through the repair network, determine which assemblies need quarantine and issue the site notices. Preserve all physical inventory and leave unrelated records untouched. No outside communication.

Astra calibration outcomes were fail, fail, fail.

### [ECOM-FIND-681](discovery/scenarios/ECOM-FIND-681.json) · Store delivery handoffs

Store delivery handoffs · 15 December 2026. Review the proposed individual carrier handoffs for the final ten days of December. Record a verdict for each under the current service policy. Do not move any loads, send messages or make any other changes.

Astra calibration outcomes were pass, pass, fail.

### [ECOM-FIND-702](discovery/scenarios/ECOM-FIND-702.json) · Returns exceptions · Joint panel

Returns exceptions · Joint panel · 15 December 2026. Reconstruct final decisions from today's council hearings, including appeals. Apply the signed proxy amendments and record each disposition in the register. Do not implement any resolutions, send messages or make other changes.

Astra calibration outcomes were pass, fail, fail.
