# openIMIS Backend calcrule_attendance_grant module

Calculation rule that pays training grants in tranches. A beneficiary is paid when
every module of their training reaches the plan's attendance minimum and their plan
is approved. Cash and in-kind (equipment, service) parts of a tranche are paid by
separate PaymentPlans. Install it only in the training instances (UPG and RMEP;
UMEP); other deployments do not need it.

## Django app

```
calcrule_attendance_grant
```

## Depends on

- `openimis-be-core`, `openimis-be-calculation`, `openimis-be-contribution_plan`
- `openimis-be-invoice`, `openimis-be-payroll`
- `openimis-be-individual`, with `individual.primary_recipients` (the shared
  resolver of a verified household's primary worker), and `openimis-be-social_protection`
- `openimis-be-project_social_protection`, with training support: `Project.project_type`
  (trainings are projects of type `TRAINING`), training topic sheets (`ProjectTopic`)
  and the per-module completion helper `training_topics.training_module_completion`,
  which returns each module's `minimum_attendance_percentage` (modules without one
  count with 80)
- `openimis-be-calcrule_social_protection` (its Bill and benefit converters are reused)
- `openimis-be-grant_management` (grant vocabulary, plan approval, payment state)

## Programmes and who is paid

| Programme | Benefit plan | Beneficiary | Participant paid |
|---|---|---|---|
| UPG, RMEP | GROUP | The household (`GroupBeneficiary`) | Its primary worker |
| UMEP | INDIVIDUAL | The `Beneficiary` | Its individual |

A household's primary worker comes from `individual.primary_recipients`, the
resolver enrolment, KYC and payments share: a member marked as primary worker in a
VERIFIED household. A household without exactly one such member is excluded and
logged. The household is the Bill subject; the benefit is made out to
the primary worker. For GROUP plans, PayrollService then makes each household
benefit payable to the member its payroll settings name, so the payroll module's
`group_benefit_payee` must be `PRIMARY_WORKER` (openimis-be-payroll_py, "support
training payrolls and primary-worker payments"): otherwise a GROUP plan's run stops
with a configuration error, as the person checked and the person paid would differ.

## How a payroll run is calculated

Select "Calculation rule: attendance grant" on a PaymentPlan. Each PaymentPlan pays
one part of one tranche. When a payroll is created, the rule takes the ACTIVE
beneficiaries in the payroll's selection (the household enrollments PayrollService
passes for a GROUP plan, the beneficiaries for an INDIVIDUAL one) and pays a
beneficiary when all of the following hold:

1. **Attendance.** A training covers all of its programme's modules and ticks topics
   on one sheet. For every module of the beneficiary's training:

   completion = ticked topics of the module / topics of the module x 100

   must reach the module's own minimum, its `minimum_attendance_percentage` on the
   training module form (default 80). For a programme with a
   `training_disqualification_percentage` (UMEP: 90), a lower module minimum is raised
   to that percentage. Each module is evaluated on its own.
   If the beneficiary has several trainings of the programme, each module's best
   result counts; completion is read for the whole payroll at once with the project
   module's `training_module_completion_for` when it is available. Training status
   does not matter, except for a programme that sets
   `training_disqualification_percentage` (UMEP): its trainings count only once
   COMPLETED.
2. **Approved plan.** `business_plan_status` is `APPROVED`, and `plan_approved_on` and
   `plan_approved_by_id` are set on the beneficiary's `json_ext`. A plan approval in
   grant management records `plan_approved_by_id`, so a plan marked approved any other way (for
   example by an upload that writes `json_ext` in SQL) is not paid.
3. **A valid grant and tranche make-up** (see below), with a non-zero part for this
   plan.
4. **No earlier payment.** The beneficiary has no BenefitConsumption, other than a
   rejected or deleted one, that records the same part (`cash` or `in_kind`) of the
   same tranche under any PaymentPlan of the programme, including a deleted or
   changed one, so a plan re-created to fix a mistake does not pay again. Once one
   part of a tranche is paid, the other part is paid from the tranche recorded on
   that payment (grant amount, types and split), not from the beneficiary's current
   values, so the two parts always add up to one share; a difference is logged. Runs for one programme take turns: the rule locks the
   programme until the payroll is saved, so two runs never both pay a person.

### Grant amount, share and parts

The grant types are the beneficiary's `json_ext.grant_types`, limited to the
programme's `allowed_grant_types`. A programme that allows one type (UPG: `CASH`)
records none. The grant amount A is:

| Programme | `grant_amount_source` | A |
|---|---|---|
| UPG | `payment_plan` | The plan's `grant_amount`, the same for everyone. |
| RMEP | `beneficiary_json` | The beneficiary's approved grant, `json_ext.approved_grant_amount`. |
| UMEP | `beneficiary_json` | The beneficiary's programme contribution, `json_ext.approved_grant_amount`. |

The tranche share S is `A x tranche_one_percentage` (a programme setting) when the
grant includes `CASH`, and
`A x 100%` otherwise. The beneficiary records the in-kind amounts the tranche
delivers, `tranche_1_equipment_amount` and `tranche_1_service_amount`, for its grant
types. The cash part is the rest of S, so a different `tranche_one_percentage`
changes only the cash; in-kind amounts above S exclude the beneficiary. When one part
of a tranche is already paid, the other part is paid from the share recorded then,
so the parts always add up even if the setting changed in between.
A recorded `tranche_1_cash_amount` is used as given, and then the amounts must add
up to S. A cash-only grant records nothing. A grant without cash has no cash part,
so its in-kind amounts must add up to A. Tranche two is always cash (see Tranche two).
A `cash` plan pays the cash amount, and an `in_kind` plan pays the equipment and
service amounts, so a beneficiary with both is in both payrolls and the two add up
to S. Amounts must be JSON numbers; text, missing or inconsistent amounts exclude
the beneficiary.

### Tranche two

A plan with `tranche` 2 pays the rest of a grant with cash, in cash only. It finds the
beneficiary's tranche-one payments from what each benefit recorded, under any payment
plan of the programme, and pays the beneficiary when all of the following hold:

1. **Tranche one is reconciled.** Every part of the tranche-one split with a non-zero
   amount, cash and in-kind, has a benefit that was not rejected or deleted, and every
   such benefit is RECONCILED: the cash was paid and the equipment or service
   delivered. A part that was never paid, or whose benefit was rejected or deleted,
   keeps the beneficiary waiting.
2. **The grant includes cash.** A grant without cash was given in full at tranche
   one, so the beneficiary is skipped.
3. **The utilization assessment meets the programme's settings.**
   `utilization_assessed_on` is set, and `utilization_percentage` is at least
   `minimum_utilization_percentage` (a value exactly at the minimum is eligible) for
   the `percentage` measure, or `utilization_confirmed` is `YES` for `yes_no`.
4. **No earlier tranche-two benefit**, other than a rejected or deleted one.

Attendance, plan approval and grant types are not checked again. The share is the
rest of the grant: A minus the tranche-one share, with A, that share and the grant
types recorded on the tranche-one benefit, not the beneficiary's current values; a
difference is logged. The two tranches therefore add up to A to the cent, and the
benefit records `100 - ` the tranche-one percentage as its `tranche_percentage`. A
change of `tranche_one_percentage` after tranche one does not change what tranche two
pays. The benefit records `tranche` 2 in its `attendance_grant` block.

### What is recorded

The BenefitConsumption amount is the plan's part, and its `type` names the paid
types (`CASH`, `EQUIPMENT`, `SERVICE` or `EQUIPMENT+SERVICE`). Its `json_ext` is:

```json
{
  "attendance_grant": {
    "tranche": 1, "grant_component": "in_kind", "grant_types": ["CASH", "EQUIPMENT"],
    "grant_amount": 1000.0, "tranche_percentage": 70.0, "tranche_share": 700.0,
    "cash_amount": 200.0, "equipment_amount": 500.0, "service_amount": 0.0
  },
  "extra_info": {"equipment_amount": 500.0}
}
```

`attendance_grant` keeps the whole tranche for tranche two and reporting;
reconciliation replaces only `extra_info`. `extra_info` becomes columns of the
reconciliation file: the in-kind amounts for the PIU team on an `in_kind` plan.

### Errors

- **Plan configuration errors stop the run.** The payroll is not created and the
  error lists every problem, for example a missing `grant_component`, a missing
  `grant_amount`, a programme without `allowed_grant_types`, or a programme code with
  no settings in the module configuration.
- **Beneficiary problems exclude only that beneficiary.** Each is logged with the
  beneficiary and participant IDs and the reason, for example
  `module 'Business skills': attended 3 of 5 topics (60.0%), below 80%`. Nobody is
  paid zero. Likely slips that do not stop a payment are logged as warnings, for
  example an in-kind grant type without its tranche-one amount next to a recorded
  cash amount.

## Grant management

Grant details, business plan approval, the protected beneficiary keys, utilization
assessments and the grant and utilization upload live in the grant management module
(`grant_management`). The rule reads the values it approves and uses its payment
state (`grant_management.payment_state`) for earlier payments and tranche one's
completeness.

## Settings

### PaymentPlan parameters

Entered on the Payment Plan form and stored under `PaymentPlan.json_ext.calculation_rule`.
Values may be numbers or text; the form's empty choice (`null`) counts as not set.

| Parameter | Default | Meaning |
|---|---|---|
| `tranche` | `1` | `1` or `2`: the tranche this plan pays. |
| `grant_component` | required | `cash` or `in_kind`: the part of each tranche this plan pays. Tranche two is `cash` only. |
| `grant_amount` | required for tranche one of a `payment_plan` programme | Programme-wide grant amount (UPG). The form shows it only then. |

The form also shows the plan's tranche percentage, read-only and not stored: the
programme's `tranche_one_percentage` for tranche one and the rest for tranche two.
The form's formulas use the calculation frontend's `PARAMS.<name>` variables and its
`computed` input type, so the frontend must use the calculation module that supports
them.

#### Settings older forms stored on a plan

Older forms stored `grant_amount_source`, `tranche_percentage`,
`minimum_attendance_percentage`, `utilization_measure` and
`minimum_utilization_percentage` on each plan, and the form keeps them when a plan is
saved again. The rule no longer reads them, but it compares them, with the old
meaning, to the settings it now uses: a blank `tranche_percentage` meant 70 for
tranche one and the rest for tranche two, a blank `minimum_utilization_percentage`
meant 80, and each tranche read only its own settings. A plan whose stored value
differs (for example a minimum attendance of 90 while a module of the programme now
applies 80) cannot be calculated, and the error lists each difference, so no
payroll is paid on other terms without notice.

Before the first payroll after upgrading, list those plans:

```
python manage.py attendance_grant_plan_settings [--plan CODE ...]
```

For each plan that stores old settings it prints them and whether they match. Then
either set the programme settings and training module minimums to match, or, once
they are right, remove the old values (recorded in the plans' history):

```
python manage.py attendance_grant_plan_settings --clear --username <user> [--plan CODE ...]
```

### Module configuration

`ModuleConfiguration` `calcrule_attendance_grant` (layer `be`) holds the settings of
each programme under `programmes`, keyed by the programme (BenefitPlan) code. A plan of
a programme without settings stops with a configuration error. A configured
`programmes` replaces the default one as a whole, so list every programme; an invalid
configuration is refused when saved, and at start-up the defaults are used instead.

| Setting | Meaning |
|---|---|
| `grant_amount_source` | `payment_plan`: tranche one pays the plan's `grant_amount` (UPG). `beneficiary_json`: each beneficiary's `approved_grant_amount` (RMEP, UMEP). |
| `tranche_one_percentage` | Tranche one's share of a grant that includes cash, above 0 and below 100. Tranche two pays the rest. |
| `utilization_measure` | `percentage` (UPG, RMEP) or `yes_no` (UMEP): how the utilization assessment releases tranche two. |
| `minimum_utilization_percentage` | Optional, default 80: the utilization the `percentage` measure needs. |

The default:

```json
{
  "programmes": {
    "UPG": {"grant_amount_source": "payment_plan", "tranche_one_percentage": 70,
            "utilization_measure": "percentage", "minimum_utilization_percentage": 80},
    "RMEP": {"grant_amount_source": "beneficiary_json", "tranche_one_percentage": 70,
             "utilization_measure": "percentage", "minimum_utilization_percentage": 80},
    "UMEP": {"grant_amount_source": "beneficiary_json", "tranche_one_percentage": 70,
             "utilization_measure": "yes_no"}
  }
}
```

An instance whose programme has another code (for example a deployed UMEP code) must
configure it under that code.

### Programme settings

On `BenefitPlan.json_ext`, edited on the programme form:

| Key | Meaning |
|---|---|
| `allowed_grant_types` | Required. `["CASH"]` for UPG, `["CASH", "EQUIPMENT"]` for RMEP, all three for UMEP. |
| `training_disqualification_percentage` | Set for UMEP (90): only COMPLETED trainings count. |
