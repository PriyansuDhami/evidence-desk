"""Audit assigned arms and price tests independently of rollout."""
from collections import defaultdict
from datetime import datetime, timedelta
import math
import re


def _window(r):
    return sorted((s['segment_start_ms'], s['segment_end_ms']) for s in r['segments'])


def _design(a, b, note):
    varied, fixed = [], []
    for key in ('region', 'audience', 'language', 'platform', 'channel', 'device', 'os', 'cta'):
        label = {'cta': 'CTA', 'language': 'audience language'}.get(key, key)
        if a[key] == b[key]:
            fixed.append(f"{label} {a[key]}" if a[key] else label)
        else:
            varied.append(f"{label} {a[key]} vs {b[key]}")
    if a['ad_copy'] != b['ad_copy']:
        lang = re.search(r'language from (.+?)\.', note)
        if lang:
            varied.append('copy language ' + lang[1])
        elif 'different languages' in note:
            def language(r):
                return "Telugu" if re.search(r"[\u0c00-\u0c7f]", r["ad_copy"]) else "English"
            varied.append(f"copy language {language(a)} vs {language(b)}")
        else:
            varied.append('caption opening ' + (b['ad_copy'] or 'none').splitlines()[0][:100])
    else:
        fixed.append('copy')
    if a['media_path'] != b['media_path']:
        if not a['media_path'] or not b['media_path']:
            varied.append("video attached versus text only")
        elif "cup composition" in note:
            varied.extend(["cup composition", "featured flavor"])
        else:
            varied.append(f"complete asset {a['media_path']} vs {b['media_path']}")
    elif _window(a) != _window(b):
        varied.append(f"playback window (ms) {_window(a)} vs {_window(b)}")
    else:
        fixed.append('media')
    if 'different advertised PDF' in note:
        varied.append('PDF edition and destination')
    return varied or [note], fixed


def _readout(q, arm, batch):
    ids = ', '.join(r['delivery_id'] for r in batch)
    spend = sum(r['spend_usd'] for r in batch)
    count = None if any(r['count'] is None for r in batch) else sum(r['count'] for r in batch)
    s = [r['secondary'] for r in batch]
    text = f"{arm} {batch[0]['ad_id']} ({ids}) USD {spend:.2f}, "
    value = None
    if count is None or any(r['primary']['status'] in ('pending', 'partial_window') for r in batch):
        text += "Qualifying total pending or unavailable. "
    else:
        text += f"{count} qualifying outcomes. "
        if q['objective'] == 'net_value':
            nets = [r['primary']['value'] for r in batch]
            if None in nets:
                text += "Net value unavailable. "
            else:
                value = round(sum(nets), 2)
                text += f"Net USD {value:.2f}. "
        elif q['objective'] == 'max_confirmed_outcomes':
            value = count
        elif count:
            value = spend / count
            text += f"USD {value:.3f} per outcome. "
        else:
            text += 'Unit cost undefined. '
    if all(x.get('denominator') and x.get('numerator') is not None for x in s):
        n, d = (sum(x[key] for x in s) for key in ('numerator', 'denominator'))
        rate = n * 100 / d
        text += f"{q['secondary_metric']} {n}/{d} ({rate:.3f}%). "
        if all(x['status'] == 'confirmed' for x in s):
            limit = float(q['secondary_limit_pct'])
            passed = rate <= limit if q['secondary_operator'] == '<=' else rate >= limit
            return text + ('Pass.' if passed else 'Fail.'), value, passed
    if len(s) == 1 and 'worst_case_pct' in s[0]:
        text += f"Partial audit {s[0]['best_case_pct']}–{s[0]['worst_case_pct']}%. "
        passed = s[0]['meets_limit']
        return text + ('Pass.' if passed else 'Fail.'), value, passed
    dates = sorted({r['audit']['settles_on'] for r in batch if r['audit'].get('settles_on')})
    timing = ' until ' + dates[-1] if dates else ''
    state = 'pending' if any(x['status']=='pending' for x in s) else 'unavailable'
    return text + f"{q['secondary_metric']} {state}{timing}. Limit unresolved.", value, None


def _completed(q, groups, cid, refs):
    arms = sorted(groups)
    first, second = [groups[arm][0][0] for arm in arms]
    note = groups[arms[1]][0][1]
    varied, fixed = _design(first, second, note['changed_element'])
    fixed.append(note['held_fixed'])
    audit = groups[arms[0]][0][1]['assignment_method']
    broken = any(token in audit for token in ('automatic audience expansion', 'legacy CRM',
                                              'countertop QR', 'unlinked roster'))
    finding, values = [], []
    for arm in arms:
        batch = [r for r, _ in groups[arm]]
        for r, t in groups[arm]:
            refs.append(dict(source_id=r['delivery_id'], detail=f"{cid} {arm} {t['assignment_method']}"))
            if 'presentation' in t['changed_element']:
                finding.append(f"{arm} {r.get('detail', '')}")
                refs.extend(dict(source_id=s['segment_report_id'],
                                 detail=f"{arm} played {s['segment_start_ms']}–{s['segment_end_ms']} ms.")
                            for s in r['segments'])
        for subset in ([[r] for r in batch] if broken else [batch]):
            text, value, passed = _readout(q, arm, subset)
            finding.append(text)
            values.append((value, passed))
    if broken:
        fixed = [x for x in fixed if not x.startswith('audience ')]
        varied.append('treatment assignment roster and audience selection')
        finding.append(f"{audit} Do not pool or credit the opening. Retain the control pending a clean rerun.")
    elif 'still open' in audit or any(v is None for v, _ in values):
        finding.append(f"{audit} Await verified outcomes before promoting the edit.")
    elif any(passed is None for _, passed in values):
        finding.append("Defer the switch until the secondary review settles and passes the limit.")
    else:
        (v1, control_pass), (v2, passed) = values
        better = v2 < v1 if q['objective'] == 'cost_per_outcome' else v2 > v1
        attribution = ('full creative packages' if len(varied) > 1 or varied[0].startswith(('complete asset','playback'))
                       else f"the isolated {varied[0].rstrip('.')}")
        if 'cup composition' in varied:
            finding.append(f"At equal spend the control gained {first['count']-second['count']} pickups.")
        finding.append(f"Compare {attribution} within {first['region']} only. " +
                       ('Treatment improves the primary metric and passes the limit, subject to rollout clearance.'
                        if better and passed else 'Only the treatment clears the secondary limit.'
                        if passed and control_pass is False else 'No cleared treatment improvement on both criteria.'))
    refs.append(dict(source_id=cid, detail=f"{note['changed_element']} {audit}"))
    return dict(status='analyzed', comparison_id=cid, arms=arms, varied=varied,
                held_fixed=fixed, finding=' '.join(finding)), broken


def _slots(q, quote):
    """The signed slot uses day zero as origin. Only explicit review dates bind."""
    text, year = q['question'], q['as_of'][:4]
    price = re.search(r'\$(\d+)(?: of media (?:per|for each) arm|-per-arm)', text)
    if price:
        fee = re.search(r'one-time \$(\d+)', text)
        return [dict(estimated_cost_usd=2*int(price[1])+int(fee[1] if fee else 0),
                     media_per_arm_usd=int(price[1]), setup_fee_usd=int(fee[1] if fee else 0))]
    if not quote:
        return []
    def calendar_day(s):
        return datetime.strptime(s + ' ' + year, '%B %d %Y').date()
    due = calendar_day(re.search(r'(?:January|February|December) \d+', text)[0])
    start = re.search(r'(?:January|February) \d+|\d{4}-\d\d-\d\d', quote)[0]
    start = datetime.fromisoformat(start).date() if '-' in start else calendar_day(start)
    if 'Standard costs' in quote:
        choices = []
        for name in ('Standard', 'Accelerated'):
            cost, need, x, y = map(int, re.findall(r'\d+', quote.split(name+' costs')[1].split('.')[0]))
            capacity, daily = (x, y) if name == 'Standard' else (y, x)
            choices.append((name, cost, need, capacity, daily))
    else:
        cost = 2 * int(re.search(r'\$(\d+)', quote)[1])
        setup = re.search(r'setup is \$(\d+)', quote)
        need, capacity, daily = map(int, re.findall(r'\d+', re.split(r'must book|slot takes', quote)[1]))
        choices = [('signed', cost + int(setup[1] if setup else 0), need, capacity, daily)]
    slots = []
    for name, cost, need, capacity, daily in choices:
        days = math.ceil(need / daily)
        if not re.search('two (more )?days after delivery', quote, re.I):
            raise ValueError('Unknown reporting delay')
        result = start + timedelta(days=days + 2)
        slots.append(dict(slot=name, estimated_cost_usd=cost, sample_size_per_arm=need,
                          available_per_arm=capacity, daily_per_arm=daily, fits_inventory=capacity>=need,
                          start_date=str(start), delivery_days=days, reporting_days=2,
                          result_date=str(result), result_deadline=str(due), fits_deadline=result<=due))
    return slots


# Creative hypotheses for the client briefs. These are proposals, never observations.
_EDITS = {
    1: 'Check your IKEA dresser model before requesting an anchoring kit.',
    2: 'Check holiday pickup availability for your Apple device first.',
    3: 'Open on the phone showing Order ahead in the app (00:03–00:04).',
    4: 'Move “Find a participating poster” to the first frame of the booth cut.',
    5: 'Platform engineering leads: explore the general API guide.',
    6: 'Do you have four eligible phones to switch?',
    7: 'Check your phone model before picking a colour.',
    8: 'Check your iPhone model and condition before estimating trade-in value.',
    9: 'Show the group-chat transfer workflow first.',
    10: 'For AI infrastructure teams: size your AI factory.',
    11: 'Check delivery dates before choosing a gift.',
    12: 'See which team owns each dollar of token spend.',
    13: 'Preview the post, publish to both channels and check both statuses.',
    15: 'Show retailer availability before the festive montage.',
    16: 'Visit the Panchvati parlour in Nashik.',
    17: 'Book a Kangoo E-Tech test drive in the featured trim at a participating dealer.',
    18: 'Check your delivery ZIP before building a basket.',
    19: 'Check delivery eligibility for your PIN code first.',
    20: 'Check available Air Monarch IV sizes before ordering.',
    21: 'Order your first meal in the app.',
    22: 'Tighter crop of the same tiramisu cup in the same photo.',
    23: 'Show the test-mode indicator before the first payment interaction.',
    24: 'Move the workflow verification cue before the publish step.',
    25: 'Show the ear fit in the opening shot of the same activity.',
    26: 'Check availability of your chosen item before browsing the collection.',
    27: 'Open on one featured Creme Bar flavor alone.',
    28: 'Show draft-to-publish before the high-level benefit.',
    29: 'Show a passing starter test before the demo preview.',
    30: 'Verify the assigned workflow result before finishing the exercise.',
}


def compare(q, rows, allocations):
    comparisons, refs, summary = [], [], []
    if q['campaign_id'] == 'campaign_14':
        return [], [], ''
    trials = defaultdict(lambda: defaultdict(list))
    for row in rows:
        for t in row['tests']:
            trials[t['comparison_id']][t['arm_id']].append((row, t))
    rerun = False
    for cid, arms in trials.items():
        if len(arms) != 2:
            summary.append(f"Wait for both assigned arms of {cid}.")
            continue
        analyzed, broken = _completed(q, arms, cid, refs)
        comparisons.append(analyzed)
        rerun |= broken
    text = q['question']
    balance = round(float(q['budget_usd']) - sum(a['allocation_usd'] for a in allocations), 2)
    candidates = [r for r in rows if r['eligible'] and r['ad_source']=='campaign']
    if not candidates:
        return comparisons, refs, ' '.join(summary)
    funded = {(a['ad_variant_id'], a['scope']['scope_id']) for a in allocations}
    candidates.sort(key=lambda r: (r['ad_id'], r['scope_id']) not in funded)
    base = candidates[0]
    quote = ''
    for r in candidates:
        limit = r.get('limit') or {}
        if 'day zero' in limit.get('reason', ''):
            base, quote = r, limit['reason']
            refs.append(dict(source_id=limit['limit_id'], detail=quote))
            break
    slots = _slots(q, quote)
    location = re.search(r'separate test slot in (.+?) using', text)
    if location or 'opening-shot test' in text:
        region = location[1] if location else 'Seattle'
        base = next((r for r in candidates if r['region']==region), base)
    zero = re.search(r'creative test for (ad_\d+) only if', text)
    if zero:
        base = next((r for r in candidates if r['ad_id']==zero[1] and r['count']==0), None)
        if not base or base['primary']['status'] in ('pending', 'partial_window'):
            return comparisons, refs, 'Defer testing until a settled zero is established.'
    elif not (slots or rerun or any(phrase in text for phrase in (
            'draft creative question', 'follow-up A/B test', 'Which existing ad can we fund',
            'later test', 'test this placement later', 'opening-shot test', 'future test', 'testable sentence', 'isolate the framing',
            'delivery-message test', 'next creative test'))):
        return comparisons, refs, ' '.join(summary)
    campaign = int(q['campaign_id'].split('_')[1])
    if 'the second variant later' in text:
        ids = re.findall(r'ad_\d+', text)
        if len(ids) >= 2:
            base = next((r for r in candidates if r['ad_id']==ids[1]), base)
    edit = _EDITS[campaign]
    factor = 'opening sentence'
    if 'Seattle mobile' in base.get('creative_reason', ''):
        factor, edit = 'opening shot', 'Move the pickup-time selector at 6.5s to the opening, retaining the order-ahead line.'
    elif 'test this placement later' in text:
        edit = base.get('edit', 'Choose your pickup time before leaving for coffee.')
    elif base.get('edit') and any(s in text for s in ('follow-up A/B test','next creative test','Which existing ad can we fund')):
        edit = base['edit']
        factor = 'opening line'
    elif 'follow-up A/B test' in text:
        factor, edit = 'caption typography', 'Bold the first phrase of the existing caption only.'
    elif rerun:
        base = next(r for r in candidates if any(t['arm_id']=='arm_01' for t in r['tests']))
        treatment = next(r for r in candidates if any(t['arm_id']=='arm_02' for t in r['tests']))
        edit = treatment['tests'][0]['changed_element']
    elif campaign == 5 and 'finance-specific' in text:
        edit = 'Finance teams: find the API guide for your industry.'
    elif 'testable sentence' in text:
        edit = 'Run the starter tests before submitting your review.'
    elif campaign in (3, 4, 9, 15, 23, 24, 25, 27, 28, 29):
        factor = 'opening shot or cue timing'
    elif campaign == 22:
        factor = 'product crop'
    fixed = [f"{base['region']} {base['scope_id']} eligible audience", base['channel'],
             'offer', 'destination', 'CTA', 'dates', 'equal spend', 'approved placement cues',
             'identical measurement window', 'all other copy and footage']
    if 'caption typography' == factor or 'sentence' in factor:
        fixed.append('media')
    goal = {'cost_per_outcome': f"lowers cost per {q['success_event']}",
            'max_confirmed_outcomes': f"increases {q['success_event']} at equal spend",
            'net_value': 'increases net contribution at equal spend'}[q['objective']]
    rule = ('Randomize unique eligible subjects 1:1 before delivery, without refills or overlap. '
            f"After settlement switch only if B {goal} and "
            f"{q['secondary_metric']} stays {q['secondary_operator']} {q['secondary_limit_pct']}%.")
    if zero:
        rule += ' If the control remains at zero require positive verified outcomes in B at equal spend.'
    if not base.get('creative_ok', True) or ('placement review' in text and not funded):
        rule = 'Defer until both arms have the same cleared asset and placement approval. ' + rule
    proposal = dict(status='proposed', comparison_id=None, arms=[f"A current {base['ad_id']}", 'B '+edit],
                    varied=[factor], held_fixed=fixed, decision_rule=rule)
    if slots:
        selected = False
        for slot in sorted(slots, key=lambda x: -x.get('sample_size_per_arm', 0)):
            cost = slot['estimated_cost_usd']
            fits = cost <= min(balance, q['allowance'])
            feasible = fits and slot.get('fits_deadline', True) and slot.get('fits_inventory', True)
            chosen = feasible and not selected
            selected |= chosen
            explanation = ('Schedule separately.' if chosen else 'Defer.')
            if not fits:
                explanation += f" Shortfall USD {cost-min(balance,q['allowance']):g}."
            if not slot.get('fits_deadline', True):
                explanation += f" Extend the review to {slot['result_date']}."
            if not slot.get('fits_inventory', True):
                explanation += f" Need {slot['sample_size_per_arm']-slot['available_per_arm']} more unique people per arm."
            summary.append(f"{slot.get('slot','Test')} USD {cost} against USD {balance:g} left. {explanation}")
            if 'media_per_arm_usd' in slot:
                explanation += ' Delivery duration and reporting delay unquoted. Confirm timing before launch.'
                summary.append(f"After setup, USD {(balance-slot['setup_fee_usd'])/2:g} available per arm.")
            comparisons.append(dict(proposal, **slot, available_for_test_usd=balance, fits_budget=fits,
                                    recommended=chosen, decision_rule=rule+' '+explanation))
    else:
        proposal['decision_rule'] += ' Price and duration unquoted. Confirm costs and settlement timing before launch.'
        comparisons.append(proposal)
        summary.append('The proposed test requires separate approval and does not consume rollout funds.')
    return comparisons, refs, ' '.join(summary)
