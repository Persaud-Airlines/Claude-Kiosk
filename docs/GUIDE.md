# Running EduSafe

## Who sees what

| | You (operator) | Organization | Principal, administrator | Teacher |
|---|---|---|---|---|
| Organizations and payments | all | its own | the school's own payments | |
| Locations, rooms, kiosks | all | its own | their school | |
| Restart, reset, rename, remove kiosks | yes | yes | yes | |
| Students, sign-ins, flags, emergency locator | **never** | **never** | yes | yes |
| Medical details | **never** | **never** | yes | only that one is on file |
| Staff | adds organization administrators | adds principals | adds staff | |

Whatever you or an organization do in a school appears in that school's audit log.

## A new customer

1. **Organizations > Add organization.** Enter the board's name and its administrator. For an independent school, use the school's name.
2. Copy the link and send it to the administrator. They choose their own password. The link works once.
3. They add their schools, invite the principals the same way, pair kiosks and subscribe. You can do all of this for them too.

An organization without an administrator is fine: each principal then pays for their own school.

The price is **$49.99 a month or $499 a year** (CAD) for each school. A new location has **7 days** to pay. After that its kiosks show "This kiosk is unavailable" for everyday use. Lockdown and fire always work.

## Payments

* **By card:** the customer clicks **Subscribe** on a location, or you click **Create payment link** and send it to them. They choose monthly or yearly. Each location is its own subscription. Stripe takes the money; payments, failures, refunds and cancellations appear here by themselves.
* **Changing or cancelling:** the customer clicks **Change plan, card or cancel**, or you do it in the Stripe dashboard. From monthly to yearly happens at once, and the unused days are taken off. From yearly to monthly happens when the paid year is over.

| In Stripe | In EduSafe |
|---|---|
| Subscribed or paid | Kiosks on within 30 seconds |
| Cancelled | Kiosks work until the end of the time they paid for, then switch off. If you cancel "immediately" in Stripe, they switch off at once |
| Card declined | 7 more days while Stripe tries again, then the kiosks switch off. Paying switches them back on |

* **By cheque or bank transfer:** click **Record a payment**, tick the locations it covers and enter the last covered day. They count as paid until then, plus 7 days.
* **Free period:** the same, with **Complimentary**.
* Recorded by mistake, or the cheque bounced: **Void this payment**. It stays in the history.
* **Export** gives a spreadsheet for your accountant. Payment history is kept when you delete a customer.

## Kiosks

Open a location to see its rooms and the kiosks in them. The menu at the end of each row has:

| Action | What happens |
|---|---|
| Rename | The name shows in the portal and on the kiosk |
| Show on screen | The kiosk shows its name in large type for 20 seconds, to find the right one |
| Restart | As soon as nobody is using it. Cancelled if the kiosk does not connect within 10 minutes |
| Factory reset | Erases the kiosk, including its Wi-Fi password. Someone has to set it up again on site. It keeps its name and history when it is paired again in the same school |
| Remove | Gone from the list at once. The kiosk erases itself when it next connects. For lost, sold or moved kiosks |

Commands reach a kiosk within 30 seconds and are blocked during a lockdown or fire. They need kiosk software **1.1.0** or newer. Older kiosks can only be reset or removed.

## When something is wrong

| Problem | What to do |
|---|---|
| You forgot your password or lost your phone | On the server PC: `cd C:\DeTechtive\backend`, then `.\.venv\Scripts\python scripts\operator_access.py EMAIL` (add `--reset-two-factor` for a lost phone) |
| A principal cannot get in | Location page > **Add or reset a principal** > enter their email > send the link |
| A kiosk is offline | Check its power and Wi-Fi. Sign-ins and sign-outs made while offline are sent when it is back, also during a lockdown |
| "Camera not detected" | See [FIRMWARE.md](FIRMWARE.md): the webcam belongs on the USB port, not the UART pins |
| A payment is missing | **Payments > Update from Stripe**. This also runs by itself every six hours. If it happens again, run `deploy\windows\connect-stripe.ps1 -Check` on the server PC |
| The server PC is broken, or data is missing | [DEPLOYMENT.md](DEPLOYMENT.md), "When the server PC is broken". Kiosks keep taking sign-ins meanwhile |
| The portal does not open | On the server PC, as administrator: `powershell -ExecutionPolicy Bypass -File C:\DeTechtive\deploy\windows\restart.ps1` |
