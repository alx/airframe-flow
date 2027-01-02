"""Illustrative operational scenarios, independent of the live data feed."""

ALERTS = {
    "lessors": "Flag a 10 percentage point fall in the 30-day estimate so you can review lease start dates.",
    "banks": "Flag a rise above 70% in the 14-day estimate before reviewing a planned drawdown.",
    "airlines": "Flag a drop below 50% in the 14-day estimate so fleet planners can review backup capacity.",
    "suppliers": "Flag a fall in the average 30-day estimate for a fixed set of programme aircraft before adjusting shipments.",
    "investors": "Flag a change in the sum of 30-day probabilities for a fixed watchlist when reviewing delivery expectations."
}


CASES = {
    "lessors": (
        "Lessors", "Which handovers need a contingency plan?",
        "Compare your next rent start with the aircraft’s latest observed activity.",
        "Check the registration and first-flight report. Compare recent candidate test days with the agreed handover window.",
        "If the window is approaching, ask the delivery team to reconfirm acceptance and review the outgoing lease extension.",
        "/radar-demo/", "Try the portfolio demo",
        "Rent shifted beyond the planned start", "Days of slippage", 14, 60,
        "Daily rent (€)", 12000, 50000, 500, "€",
        "Assumes rent begins at handover. This is a timing difference, not a forecast of lost income."),
    "banks": (
        "Banks", "When could a drawdown move?",
        "Check whether a planned aircraft funding date still fits the delivery schedule.",
        "Compare reported delivery pace with the aircraft’s latest test activity. Check the number of aircraft covered by each forecast window.",
        "If the timing looks uncertain, request an updated acceptance schedule before reserving funds. Verify draw conditions against the facility documents.",
        "/#predictions", "Check delivery risk coverage",
        "Funding in a later period", "Drawdowns crossing month-end", 2, 10,
        "Amount per drawdown (€m)", 45, 150, 1, "€m",
        "Assumes equal draw sizes. The total is funding moved between periods, not credit exposure or expected loss."),
    "airlines": (
        "Airlines", "How much backup capacity could you need?",
        "Test a fleet plan against a later entry into service.",
        "Find the expected aircraft by registration. Compare recent activity and first-flight reporting with the planned acceptance date.",
        "If acceptance remains uncertain, compare reserve aircraft availability with the rotations at risk before changing the timetable.",
        "/toulouse/aircraft/", "Find and compare aircraft",
        "Flights needing cover", "Days without the aircraft", 7, 45,
        "Scheduled flights per day", 4, 10, 1, "flights",
        "Assumes one aircraft and a constant schedule. Include induction time when estimating days without the aircraft."),
    "suppliers": (
        "Suppliers", "Should the next shipment change?",
        "Check a change in customer demand against activity at the relevant assembly site.",
        "Compare the 13-week programme trend with local first flights and reported deliveries. Check for gaps in reception before interpreting a slowdown.",
        "If the trend persists, confirm the revised call-off with the buyer before changing shifts or releasing kits.",
        "/toulouse/programmes/", "Compare programme trends",
        "Kits to reschedule", "Aircraft moved to a later batch", 3, 30,
        "Kits per aircraft", 2, 20, 1, "kits",
        "Assumes identical kit requirements. Flight activity alone cannot establish production volume or purchase orders."),
}

CALCULATOR = """
<script>
const example = document.querySelector('.scenario');
const inputs = [...example.querySelectorAll('input')];
function updateExample() {
  const format = n => Number(n).toLocaleString('en-GB');
  inputs.forEach(input => input.nextElementSibling.textContent = format(input.value));
  const unit = example.dataset.unit;
  const amount = format(inputs[0].value * inputs[1].value);
  const suffix = unit.startsWith('€') ? unit.slice(1) : ' ' + (amount === '1' ? unit.slice(0,-1) : unit);
  example.querySelector('output').value = (unit.startsWith('€') ? '€' : '') + amount + suffix;
}
example.addEventListener('input', updateExample);
updateExample();
</script>"""


def pages():
    for slug, case in CASES.items():
        (team, question, intro, signal, decision, url, link, metric,
         first, x, max_x, second, y, max_y, step, unit, note) = case
        cards = f"""<section class="decision"><h2>{question}</h2>
<p>{signal}</p><p>{decision}</p><a href="{url}">{link} →</a></section>
<section class="scenario" data-unit="{unit}"><h2>Illustrative scenario</h2>
<label>{first}<input type="range" min="0" max="{max_x}" value="{x}"><span>{x}</span></label>
<label>{second}<input type="range" min="{step}" max="{max_y}" step="{step}" value="{y}"><span>{y:,}</span></label>
<p>{metric}</p><output aria-live="polite"></output><small>{note}</small>
<noscript>Enable JavaScript to calculate this example.</noscript></section>
<section style="grid-column:1/-1"><h2>Proposed delivery probability alert</h2><p>{ALERTS[slug]}</p>
<p><a href="/delivery-probability/#backtest">Review the model and backtest</a></p>
<a href="/contact/">Ask about alerts for {slug} →</a></section>{CALCULATOR}"""
        yield f"customers/{slug}", (f"Airframe Flow for {team.lower()}", intro, cards)


def team_links():
    return ' '.join(f'<a href="/customers/{slug}/">{case[0]}</a>' for slug, case in CASES.items())
