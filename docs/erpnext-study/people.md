# People and setup: Frappe HR + ERPNext setup compared with RetailersWish

Path roots. `hr/` = hrms/hrms/hr/doctype, `pay/` = hrms/hrms/payroll/doctype, `hrms/` = hrms/hrms, `setup/` = erpnext/erpnext/setup.
Ours: `app/` = RetailersWish/backend/app, `src/` = RetailersWish/frontend/src. `Payroll.tsx` = src/pages/Payroll.tsx.

"Missing" was checked by searching backend/app, backend/migrations and frontend/src for several words each (listed at the end).

## Features

### 1. Daily attendance
- One record per person, day and shift; a duplicate is refused (hr/attendance/attendance.py:105-144). Not before the joining date (:93-103).
- An approved leave for that day overrides the typed status, to On Leave or Half Day (:187-223).
- Statuses: Present, Absent, On Leave, Half Day, Work From Home (:71). A half day says what the other half was, paid or absent (`half_day_status`, :60, :225-228).
- Cancelling unlinks the check-ins behind it, so the day can be worked out again (:249-264).

Ours: **have**. app/employees.py:104 (present, half, absent, leave, off), refusals before joining, after leaving, in the future and after the payslip (:148-168), newest mark wins (:107-111). **Differs:** a half day always loses half the pay (app/payroll.py:55-56). "Half day worked, half day paid leave" cannot be recorded.

### 2. Check-in and check-out, automatic attendance
- A log has a time, optional IN/OUT, a device and a place (hr/employee_checkin/employee_checkin.py). The same person, time and direction twice is refused (:62-77). A biometric device is matched by an ID on the employee (`attendance_device_id`, `add_log_based_on_employee_field`).
- With a shift location set, a check-in further away than its radius is refused (`validate_distance_from_shift_location`).
- Hours are either first-in to last-out, or the sum of each in/out pair (`calculate_working_hours`).
- Below one hours limit the day is Absent, below a second one it is Half Day, otherwise Present (hr/shift_type/shift_type.py:327-336). Both limits are halved on a half holiday (:225-227).
- An hourly job marks absent whoever has a shift, no log and no holiday (:338-384), after a set number of buffer days (:406-409).

Ours: **missing**. Attendance is typed by someone with `staff.attendance.edit`. app/shifts.py is about a cashier's cash. app/field.py records places of customer visits, not working time.

### 3. Late arrival and early leaving
- Late when the first IN is after shift start plus a grace period; early when the last OUT is before shift end minus a grace period (hr/shift_type/shift_type.py:313-325).
- These are flags only. Nothing in payroll takes money off for them. The monthly sheet counts them (hrms/hr/report/monthly_attendance_sheet/monthly_attendance_sheet.py:733-738).

Ours: **missing**. No late mark, minutes or count.

### 4. Shifts and rosters
- A shift has start and end times and may cross midnight; with its buffers it must be under 24 hours (hr/shift_type/shift_type.py:98-117).
- Shifts are assigned for dates; overlapping ones are refused. A request that is approved creates the assignment, and cancelling it cancels that (hr/shift_request/shift_request.py:68-97).

Ours: **missing**. An employee has only a weekly day off (migrations 0013_payroll.py:21).

### 5. Overtime
- Overtime = hours worked beyond the shift length, only on Present days (hr/employee_checkin/employee_checkin.py, `get_overtime_data`).
- Rate: a fixed amount per hour, or (chosen pay components / paid days) / shift hours (hr/overtime_slip/overtime_slip.py:352-383).
- Multipliers: standard, weekly day off, public holiday (:407-418). Optional cap on hours per day (:108-115).
- The slip creates an extra pay line for the month (:248-263).

Ours: **partly**. Minutes are typed per day (app/employees.py:117) and paid at a fixed rate per hour (app/payroll.py:116-123). **Missing:** a higher rate on days off or holidays, and a rate worked out from the salary.

### 6. Work on a day off, and compensatory leave
- Work on a holiday, with attendance to prove it, adds that many leave days (half days count half) to the balance from the next day (hr/compensatory_leave_request/compensatory_leave_request.py:61-118). Cancelling takes them away (:132-149).

Ours: **missing**. For a monthly salary "present" and "off" both pay a full day (app/payroll.py:55), so coming in on the weekly day off earns nothing extra unless overtime or a bonus is typed. (A daily wage does pay for it.)

### 7. Leave types and balances
- Types: without pay, partly paid, earned, compensatory, optional, carried forward, encashable (hr/leave_type/leave_type.py:20-42).
- An application over the balance is refused unless the type allows going below zero; then it only warns (hr/leave_application/leave_application.py:533-561).
- Also refused: overlap (:563-606), too many days in a row (:632-650), days already marked present (:709-736), days whose salary is made (:450-473).
- Holidays inside a leave do not count unless the type says so (:1037-1040).
- Someone who joins mid-year gets a share: yearly days x days left / days in the year, rounded (hr/leave_policy_assignment/leave_policy_assignment.py:543-557).
- Earned leave is added each month, quarter or half-year, never above the yearly number (hrms/hr/utils.py:567-597).
- Carry forward: unused days move to the new year up to a maximum, and can expire after some days (hr/leave_allocation/leave_allocation.py:287-312, :347-358).

Ours: **partly**. One yearly number per person (0013_payroll.py:22), used days counted per calendar year (app/employees.py:135-136), a tag "Over" (Payroll.tsx:329-330). **Differs:**
- Over the number, leave is still paid in full with no warning on the Salaries screen or in the payslip (app/payroll.py:55-56; nothing there reads `leave_days`).
- No unpaid leave as such (use Absent), no half leave, no share for mid-year joiners, no carry forward. "My pay" receives `leave_days` (app/payroll.py:532) but does not show the balance (Payroll.tsx:708-735).

### 8. Asking for leave
- The employee applies, an approver accepts or refuses, and approval writes the attendance (hr/leave_application/leave_application.py:307-380). Cancelling restores it (:383-432). Self-approval can be blocked (hr_settings `prevent_self_leave_approval`). Blocked dates stop leave on busy days (:490-496).

Ours: **missing**. "My pay" only shows things (Payroll.tsx:708-735). A manager can mark leave ahead (app/employees.py:155-156).

### 9. Holiday list
- A list of dates for a period, with weekly days off filled in, public holidays of the country and state loaded, and half holidays (setup/doctype/holiday_list/holiday_list.py:53-116). The employee's own list wins over the company's (setup/doctype/employee/employee.py:651-677).
- Holidays are left out of leave, automatic absence and the count of unmarked days (pay/payroll_entry/payroll_entry.py:1351-1389).

Ours: **missing**. No list of shop holidays. On Diwali each person has to be marked "Day off" by hand; the only bulk button marks the rest *present* (Payroll.tsx:303-304). For a daily wage "Day off" pays nothing (app/payroll.py:56), so a paid holiday can only be entered as "Paid leave", which uses up their leave.

### 10. Leave encashment
- Days = balance less days that cannot be cashed, up to a maximum (hr/leave_encashment/leave_encashment.py:142-183). Amount = days x a fixed rate per day (:231-255). It becomes an extra pay line or a payable (:98-101), and lowers the balance (:300-307).
- A draft can be made by itself when the leave year ends (hrms/hr/utils.py:473-500).

Ours: **missing**. It can only be typed as a bonus.

### 11. Salary structure, components and payslip formula
- Earnings and deductions, each with an amount or a formula and a condition (pay/salary_slip/salary_slip.py:1522-1533).
- A part that depends on paid days = amount x paid days / working days (:2373-2383).
- Working days either include holidays or not (:597-603). Half day pays a set fraction, 0.5 by default (:583). Unmarked days count as present or absent by a setting (:641-651).
- One slip per person and period (:402-425); net below zero is refused on submit (:277-279).

Ours: **have**, simpler. Shares of calendar days, half day = half, unmarked = paid for monthly and unpaid for daily (app/payroll.py:54-57, :94-124); one slip per month (:428-429); net below zero refused (:387-388). **Missing:** named allowances (HRA, conveyance) on the slip: only `basic` and the total exist. The base is always the calendar month, so "salary / 26" or "/ 30" is not possible.

### 12. Extra pay and deductions noted during the month (Additional Salary)
- A line for one person, component and date, or repeating between two dates (pay/additional_salary/additional_salary.py:154-175). Overlapping repeats of the same component are refused (:123-151).
- The slip of that period picks it up. Incentives, bonuses, encashment, gratuity and overtime all use it (pay/employee_incentive/employee_incentive.py:55-76, pay/retention_bonus/retention_bonus.py:50-83).

Ours: **partly**. One bonus and one deduction, typed only while making the payslip, after the month is over (app/payroll.py:272-279, :425-426). Nothing keeps a fine of the 5th or an incentive of the 12th until then, nothing repeats (room rent, phone allowance), and there is one note for both. "Make payslips" for everyone cannot add a festival bonus (Payroll.tsx:550).

### 13. Changing a salary back in time (arrears)
- Works out past slips again with the new salary and pays the difference per component as one extra line (pay/arrear/arrear.py:131-149). Payroll Correction gives back days that were wrongly unpaid, never more than were taken (pay/payroll_correction/payroll_correction.py:47-83).

Ours: **missing**. A salary can start on any day since joining (app/employees.py:234-238). Payslips already made stay as they are and nobody is told. The way out is to cancel and remake each one, which is refused once it is paid (app/payroll.py:458-459).

### 14. Gratuity
- Needs a last working day (pay/gratuity/gratuity.py:229-234), one per person (:57-65).
- Years = (days employed, less unpaid leave, less absence when payroll follows attendance) / days per year, rounded to the nearest year (:207-215, :236-279). Under the minimum it is refused (:217-222).
- Amount = last full chosen pay x years x fraction (:293-295). The Indian rule: 5 years, 15/26, rounded years (hrms/regional/india/setup.py:258-281).

Ours: **missing**.

### 15. Full and final settlement
- Needs the last working day (hr/full_and_final_statement/full_and_final_statement.py:77-85).
- Collects held salaries, gratuity, expense claims, bonus and leave encashment to pay, and all open advances and loans to get back (:182-194, :247-299, :317-329).
- Lists things the person still has. Each must come back, or its cost is taken off (:165-179, :331-367). Cannot be finished with an unsettled line (:157-163).

Ours: **partly**. With a last day set, that month's payslip can be made the day it ends (app/payroll.py:330-331, :425) and an open advance keeps the person in the list (:222). **Missing:** the last payslip still takes back only the agreed monthly part of the advance (:347-348); no leave encashment, gratuity, list of things to return, or single sheet.

### 16. Login of someone who left
- Setting an employee to Left needs a leaving date (setup/doctype/employee/employee.py:409-410) and switches off their login (:416-439). It also offers to switch off their salesperson (:709-724).

Ours: **missing**. `edit_employee` (app/employees.py:91-99) stores `left_on` and touches neither `users` nor `salespeople`; no sign-in code reads `left_on`. The form says nothing about it (Payroll.tsx:99).

### 17. Advances
- An advance has a purpose and is settled by claims, returned, or cut from salary (hr/employee_advance/employee_advance.py:150-179). Return cannot exceed what is unclaimed (:251-252); cuts already planned count (pay/additional_salary/additional_salary.py:311-330).

Ours: **have**. Given, repaid, opening, monthly cut, taken back in payslip, cancel with check (app/payroll.py:174-266, :345-348). **Missing:** settling an advance with money spent for the shop (next point).

### 18. Expense claims
- Lines with a claimed and an approved amount, an approver, and optional block on approving one's own (hr/expense_claim/expense_claim.py:217-227, :241-251). Books the cost against what the shop owes the employee, after using open advances (:324-393). Cancelling reverses both (:264-280).

Ours: **missing**. An expense is always money leaving the shop at once (app/money.py:110-139). Petrol money given to a driver, or change paid from someone's own pocket, cannot be put on their account.

### 19. Loans to staff
- Needs the separate Lending app. The instalment due by the end of the period is added to the slip, never more than what is due (pay/salary_slip/salary_slip_loan_utils.py:25-71), and reversed on cancel (:162-169).

Ours: **not needed**. An advance with a monthly cut does this without interest.

### 20. Income tax
- Slabs with conditions, relief up to a limit, marginal relief, extra charges (pay/income_tax_slab/income_tax_slab.py:66-125; hrms/regional/india/utils.py:247-262).
- Yearly income = earned so far + this month + months to come. It adds income and tax from before the software, typed once (`taxable_earnings_till_date`, `tax_deducted_till_date`; pay/salary_slip/salary_slip.py:2152-2185), and warns when that is missing (pay/salary_structure_assignment/salary_structure_assignment.py:373-377).
- Tax this month = (yearly tax - tax paid) / months left (salary_slip.py:2085-2094). Tax on a bonus can be taken at once (:2096-2102).
- Old regime: HRA exemption is the least of three amounts (hrms/regional/india/utils.py:156-172).

Ours: **partly**. New regime, rebate, marginal relief, cess, spread over the months left (app/pay_returns.py:30-71); the shop types the amount. Old regime: not needed. **Wrong:** months already worked without a payslip are left out. See "Bugs".

### 21. PF, ESI and professional tax
- HRMS ships only component names (hrms/regional/india/data/salary_components.json). No rates, ceilings, returns or files; the shop writes its own formulas.

Ours: **have, better**. Rates, ceiling and wage rule (app/payroll.py:44-51, :127-143), PF file and ESI list (app/pay_returns.py:74-113). **Differs:** a formula in HRMS can give another professional tax in one month. Ours is one fixed amount (app/payroll.py:140), so in states that take more in February it has to be changed twice a year.

### 22. Payroll run and bank file
- Creates all slips, refuses ones that exist (pay/payroll_entry/payroll_entry.py:133-161), and can stop on unmarked attendance (:123-131, :1351-1389).
- Bank list: date, name, bank, account number, IFSC, amount; people without a bank account are left out (hrms/payroll/report/bank_remittance/bank_remittance.py:76-95).
- A salary can be held for some months and released later (pay/salary_withholding/salary_withholding.py:91-115).

Ours: **partly**. Make and pay everyone, with a warning for unmarked days (Payroll.tsx:541-573). **Missing:** account number and IFSC as fields (`pay_to` is free text, 0013_payroll.py:57), a file to save (the table in "Pay everyone" has no name, so no CSV button: Payroll.tsx:568, src/ui.tsx:415), leaving someone out, and a different method per person. The payment form shows `pay_to` as text only (Payroll.tsx:659), although `upiLink` and `Qr` exist (src/qr.tsx).

### 23. The payslip itself
- Emailed on submit, optionally with a password (pay/salary_slip/salary_slip.py:287-291). Shows year to date (:2585) and leave balances (:2680-2699).

Ours: **partly**. Printed (src/printing.tsx:362-392) and visible to the person with a login (app/payroll.py:518-533). **Missing:** sending it on WhatsApp, which most shop staff need because they have no login, and the leave balance.

### 24. Monthly attendance sheet
- Totals per person: present, absent, leave by type, holidays, unmarked, late, early (hrms/hr/report/monthly_attendance_sheet/monthly_attendance_sheet.py:149-180, :518-576).

Ours: **partly**. A grid with letters (Payroll.tsx:357-376), without totals, printing or CSV.

### 25. Staff documents
- Type, number, file, expiry date, status and due date (hr/employee_document/employee_document.json; hr/employee_document_type/employee_document_type.py:19). Onboarding is a checklist tied to a job offer (hr/employee_onboarding/employee_onboarding.py:124-137).

Ours: **missing** for staff. Expiry warnings exist for the store's drug and FSSAI licence and for trading partners (app/licences.py:19-28). `stores.pharmacist` is text without a date (app/staff.py:117, :129). Onboarding itself: not needed.

### 26. Vehicle log
- Odometer may not go down (hr/vehicle_log/vehicle_log.py:38-55). Fuel = quantity x price, plus service costs, becomes one expense claim (:92-114). Cancelling sets the reading back (:74-88).

Ours: **missing**. A trip has a vehicle number and a driver (app/trips.py:23-24), no reading or fuel. An expense category covers the money. Low value.

### 27. Birthday and work anniversary reminders
- Daily emails to colleagues, and holiday reminders weekly or monthly (hrms/controllers/employee_reminders.py:20-109, :209-236).

Ours: **not needed** for staff. Customers have birthdays (app/members.py:108-140).

### 28. Deleting trial transactions
- Lists what would go, refuses protected and excluded kinds (setup/doctype/transaction_deletion_record/transaction_deletion_record.py:170-247), one run at a time (:278-291), only a system manager (:165), keeps masters, sets counters back. Demo company data can be cleared with one click (setup/demo.py:12-32).

Ours: **missing**. A shop can only be closed and erased as a whole by the service's team, 366 days later (app/panel/shops.py:182-195). Ledger tables refuse deletion (0013_payroll.py:196-199). A shop that practises during the trial keeps its test bills, or signs up again under another shop code.

### 29. Email digest
- Daily, weekly or monthly, for the period before (setup/doctype/email_digest/email_digest.py:971-990). Income, expenses, bank, receivables, payables, orders to bill and deliver, and overdue purchase orders (:1030-1069). Each person sees only what they may (:131-139).

Ours: **partly**. Every evening by email, by role (app/automatic.py:152-183): sales, returns, money received, dues, low stock, bills to check, licences (:132-149). **Missing:** expenses, late supplier orders, customer orders due, instalments, a weekly or monthly version, and WhatsApp for the owner.

### 30. Naming series
- Prefix per document type, chosen by the user (erpnext/utilities/naming.py:9-60).

Ours: **not needed**. Numbers run by type and financial year (app/documents.py:63-70), and each counter device has its own bill series (app/sales.py:63-79).

### 31. Terms and conditions
- Named texts, for selling or buying, one default per company, filled in on quotation, order, invoice and purchase order (setup/doctype/terms_and_conditions/terms_and_conditions.py, `get_default_terms`, `set_terms`, `get_terms_module`).

Ours: **partly**. One text of 300 letters at the end of bills (`bill_footer`, app/staff.py:64). Quotations print through the same page, so they get the bill's text (src/printing.tsx:453-466, :306). Purchase orders have only a note typed each time (:429).

### 32. Authorization rules
- Limit on total, average discount, or discount per customer, item or item group. Rules for a person come before a role's, then general ones (setup/doctype/authorization_control/authorization_control.py:165-262). Above it only a named person or role may submit (:27-71).

Ours: **partly**. One discount limit for the shop and a permission to pass it (app/sales.py:303-306); the same idea for credit limits. **Missing:** a limit per role (cashier 5%, manager 15%). Limits per item or customer: not needed.

### 33. Data import and opening balances
- Import of any record. Opening invoices one by one, each with its own due date (erpnext/accounts/doctype/opening_invoice_creation_tool/opening_invoice_creation_tool.py:120-131, :259-279).

Ours: **have** for items with opening stock (app/items.py:349-426) and parties with what they owe (app/parties.py:261-330); opening advances of staff (app/payroll.py:205). **Differs:** the opening due is one sum dated the day of the import, so ageing starts that day. Unpaid salary from before has no opening entry (0013_payroll.py:142-143 allows it for advances only).

## Worth building

| # | What is missing | Rule to implement | Size | Where |
|---|---|---|---|---|
| 1 | **Login stays open after the last day of work** | When `left_on` is past, refuse sign-in and end sessions of the linked `user_id`; stop offering the linked salesperson. Never for the last active owner. When `left_on` is set, say so in the form. Undo when the date is cleared | S | app/employees.py:91 `edit_employee`, `end_sessions` in app/staff.py, app/jobs.py for a future date, Payroll.tsx `EmployeeForm` |
| 2 | **Extra pay and deductions noted in the month** | Entry: person, date, amount, add or take off, reason, once or every month until a date. The payslip of that month lists each with its reason; an entry in a made payslip is locked; cancelling the payslip frees it. One screen to give everybody a festival bonus (fixed amount or % of salary) | M | new table, app/payroll.py `Run.figures`, `SlipForm`, `MakeAll`, src/printing.tsx |
| 3 | **Shop holidays** | List of dates per store with a name. An unmarked day on it counts as "holiday": paid for monthly and for daily wages (setting for daily), uses no leave. An explicit mark still wins | M | new table, app/employees.py, `PAID` and `worked()` in app/payroll.py, Payroll.tsx grid |
| 4 | **Work on a day off or holiday** | When someone is present on their weekly day off or a holiday, choose per person: nothing, one more day's pay (x1 or x2), or one day added to their leave. Half day counts half. Cannot be used before that day | M | app/payroll.py `worked()`, app/employees.py; together with 3 |
| 5 | **Leave balance that is applied** | Balance = yearly days x (days left in the year / days in the year) for joiners, + carried over (up to a maximum) + earned, - used. Half-day leave counts 0.5 and pays the full day. Over the balance: warn when marking and before "Make payslips". Show it on the payslip and in My pay | M | app/employees.py:86-105 and :148, app/payroll.py, Payroll.tsx |
| 6 | **Paying staff: UPI code, bank list, leaving people out** | Account number, IFSC (4 letters, 0, 6 characters) and UPI ID as fields. In "Pay everyone": untick people, method per person, "Save as CSV" with name, account, IFSC, amount. In "Pay": UPI QR with the exact amount | S | `pay_terms`, app/employees.py `PayTerms`, Payroll.tsx `PayAll` and `PayForm`, reuse src/qr.tsx |
| 7 | **Payslip on WhatsApp, attendance totals** | Button that opens WhatsApp with month, days, earned, taken off, to pay. Per person in the month grid: present, half, leave, absent, overtime; CSV and print | S | Payroll.tsx `SalaryDialog`, `MonthGrid`; `whatsapp()` in src/format.ts |
| 8 | **Leaving sheet** | When the last day is set: last payslip takes back the whole advance (not the monthly part), adds unused leave x (salary / 26 or 30), adds gratuity from 5 years: last basic x 15/26 x years, a part over 6 months counts as a year. List of things given (keys, phone, uniform) that come back or are taken off. Prints as one page for signature | M | app/payroll.py `figures`, new screen part in Payroll.tsx |
| 9 | **Money spent for the shop by staff** | Expense "paid by an employee": cost is booked at once; it first lowers their advance, the rest is owed to them and paid with the salary or in cash. Cancelling reverses both | M | app/money.py `enter_expense`, `staff_entries` kinds, postings view |
| 10 | **Salary raised back in time** | When the new start day lies in months with payslips: show the difference (new - paid, same days) and offer it as an extra line (item 2) in the next payslip | M | app/employees.py:233 `set_pay`, app/payroll.py `worked()` |
| 11 | **Late marks** | Mark "late" with minutes next to Present. Optional shop rule: every N late marks in a month cost half a day. Shown on the payslip with the count. (HRMS only flags; the deduction is our idea) | S | app/employees.py `Mark`, app/payroll.py |
| 12 | **Start clean after practice** | Only the owner, only during the free trial, once, after typing the shop code: removes bills, purchases, stock moves, money and dues; keeps items, parties, staff, settings. Refused once an e-invoice was sent or a month locked. The log keeps that it happened | L | app/subscriptions.py, app/forget.py has the order for deleting a shop |
| 13 | **Overtime rate by itself** | Hour rate = salary / (days x hours a day) when none is typed, with x2 on days off and holidays | S | app/payroll.py:116 |
| 14 | **Staff certificates that expire** | Name, number, valid until (pharmacist registration, driving licence, food handler's medical). In the same warning list and evening email, 60 days before | S | app/licences.py, app/employees.py |
| 15 | **Staff ask for leave on the phone** | From My pay: dates and reason; the manager says yes or no; yes writes the marks. Refused on days with a mark or a payslip | M | app/payroll.py:518, app/employees.py |
| 16 | **Fuller evening summary** | Add expenses of the day, supplier orders past their date, customer orders due tomorrow, unpaid salaries; a weekly version on Monday | S | app/automatic.py:132 `summary_text` |
| 17 | **Discount limit per role** | A number on the role; empty means the shop's limit | S | app/staff.py `RoleEdit`, app/sales.py:304, src/pages/Counter.tsx:203 |
| 18 | **Terms for quotations and purchase orders** | Two more texts beside the bill's | S | app/staff.py `BusinessEdit`, src/printing.tsx:406, :453 |
| 19 | **Professional tax in February** | Second amount used only in February, empty means the same | S | `pay_terms`, app/payroll.py:140 |
| 20 | **Staff check in on a phone or tablet** | In and out with time and, if wanted, the place; under X hours is a half day; the manager confirms. Reading a file from a fingerprint device later | L | new, after 11 |

Left out: recruitment, appraisals, onboarding, shift rosters with requests, old tax regime, loans with interest, salary formulas, naming series, vehicle log.

## Bugs in our code seen on the way

1. **Income tax estimate leaves out months already worked.** app/pay_returns.py:60-65 counts only made payslips plus months from *today* on. Payslips cannot be made before October 2026 (app/payroll.py:47), so April to September are missing for everybody in 2026-27, and nothing says so. Example: 2 lakh a month since April, October and November made, opened on 25 December 2026: income 12 lakh, tax 0. Really 24 lakh and about 2.92 lakh of tax. The same happens every January when December's payslip is not made yet. tests/test_pay_returns.py:52 expects this sum. HRMS solves it with "earned and taxed before this software".
2. **People who left vanish from "Still to pay, all months".** `Run.people` keeps only those who worked in the chosen month (app/payroll.py:309-310); Payroll.tsx:496 and :507 build "all months" and "Pay everyone" from that list. Someone who left on 28 November and was not paid disappears from December's page on.
3. **Ex-employees can still sign in** (feature 16).
4. **Dates can change under a made payslip.** app/employees.py:91-99 has no check. Payslip for all of December made, then last day set to 15 December: the payslip stays whole. The other way: payslip made up to the 15th, then the last day moved to the 31st: those days are never paid, as the month already has a payslip.
5. **Leave over the yearly number is paid without a word** when making payslips (feature 7). Only the Attendance page shows "Over".

## Words searched for "missing" claims
holiday, festival, closed day, shut / check-in, clocked, punch, biometric, came at, working hours / late, left early, early exit / gratuity, settlement, final pay, notice period, severance / encash, carry forward, carried, left over, unused, quota / loan / comp off, compensat / arrear, back pay, backdat / odometer, mileage, fuel, petrol, diesel, vehicle, driver / reimburs, claim, own pocket, own money, petty / aadhaar, id proof, birth, emergency, certificate, expiry, until / ifsc, account number, neft, upi:// / left_on / uniform, holder, given to / approv / roster, rota, timetable, morning / allowance, hra, component / withh, hold back / incentive, bonus / demo, sample data, start over, wipe, clean slate / discount_limit / terms, conditions, footer.
Only code was read; nothing was run.
