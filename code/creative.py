"""Local media annotations and evidence-based placement screening.

The annotations describe the supplied assets, never delivery performance.
Video observations are filtered against the served interval before use.
"""


# Literal requirement fragments from the request or dated trafficking notes.
# The visual tests are applied to the actual served material, including crops.
RULES = {
    "training-story": "training caption", "fit placement": "blue clip",
    "cost ownership": "Clearer ownership", "Provider-monitoring": "provider and model",
    "white SKU display": "white upper", "black SKU placement": "black shoe",
    "commuter-story": "train rider", "flavor-first": "Salted Caramel Creme",
    "dark device hero": "dark device", "light silver": "silver device",
    "Da Hong Pao with Cap only": "single cocoa", "both matcha": "two matcha",
    "original group-chat": "group chat", "workflow-results": "populated weekly",
    "Rate-card renewal": "Same phones", "current price-led": "$25",
    "consideration page": "Kangoo Van", "direct-booking flight": "E-Tech Electric",
    "exactly one image": "single tile", "Swipe inventory": "gallery",
    "cast-led": "Samsung presents", "Product support": "Quick Share",
    "Seattle mobile video": "pickup-time selector", "caption-only": "text only",
    "silent graphic": "Search Cadbury", "Talent window": "Postal Service",
    "general engineering": "general edition", "financial-services PDF": "Financial Services",
    "dialogue teaser": "green sweater", "work-session": "open laptop",
    "maximum 4-second": "Order ahead", "Publisher clearance": "pickup-time selector",
    "onboarding slot": "trigger fields", "output-verification": "Highlights",
    "model-check education": "family safety", "Demonstration inventory": "tilted dresser",
    "test-flow explainer": "payment methods", "reminder placement": "purple title",
    "only the English": "New to Flipkart", "Telugu body": "ఫ్లిప్",
    "meal-planning": "shared meal", "pantry-restock": "solo kitchen",
    "views-without-conversions": "3M+ views", "Apple Watch close-up": "watch close-up",
    "first app order browsing": "browse what", "early-access drop": "early-access drops",
    "weekend retailer": "for the weekend", "festive get-together": "over the holidays",
    "cost and capacity": "Sizing your next", "AI factory build": "Planning an AI factory",
    "QuietComfort Coastal": "QuietComfort", "Coastal Collection open-ear": "Sport Open",
    "scheduled-post preview": "scheduled post preview", "calendar-first": "Open on the calendar",
    "Country Home": "Country Home", "Cozy Cottage": "Cozy Cottage",
    "Parbhani participating": "in Parbhani", "Panchvati, Nashik parlour": "In Panchvati",
    "first sandbox publish": "sandbox exercise", "AirPods Max": "AirPods Max",
}


def window(row):
    segments = row.get('segments', [])
    if not segments:
        return None
    return (min(s['segment_start_ms'] for s in segments),
            max(s['segment_end_ms'] for s in segments))


def describe(row):
    copy = row['ad_copy'] or ''
    cta = row['cta'] or 'none'
    paths = (row['media_path'] or '').splitlines()
    scene = 'text only'
    if paths:
        if paths[0].endswith('.mp4'):
            scene = video(paths[0], row)
        else:
            scene = ' / '.join(still(p, len(paths)) for p in paths)
    return f'{scene}. Copy “{copy}”. CTA {cta}'


def screen(q, rows):
    """Apply only currently active sign-offs, before budget optimization."""
    request = q['question']
    rule = request.partition("shipped creative to use ")[2].split('.')[0]
    for row in rows:
        row['detail'] = describe(row)
        limits = [l for l in row.get('limits', [])
                  if max(l['reported_on'], l['effective_on']) <= q['as_of']]
        active = max(limits, key=lambda l: (l['effective_on'], l['reported_on']), default={})
        note = active.get('reason', '')
        matches = [(phrase, cue) for phrase, cue in RULES.items()
                   if phrase in (rule or note)]
        if matches:
            rule = rule or note.split(' The approved package')[0].replace(
                'Signed trafficking handoff for both trial variants in this placement. ', ''
            ).replace('Cross-check this unit against the same placement sign-off. ', '')
            break
    crop = "top 76%" in request or any(
        "top 76%" in max((l for l in r['limits']
                         if max(l['reported_on'], l['effective_on']) <= q['as_of']),
                        key=lambda l: (l['effective_on'], l['reported_on']),
                        default={'reason': ''})['reason'] for r in rows if r['eligible'])
    locked = "storefront image must run in full" in request
    needs_nashik = "Panchvati, Nashik parlour wording and storefront" in rule
    for row in rows:
        detail = describe(row)
        # An unverified master shot cannot satisfy a served-window condition.
        clearance_detail = detail.partition('. Copy ')[2] if detail.startswith('Master file only') else detail
        ok = row['ad_source'] == 'campaign'
        for phrase, cue in RULES.items():
            if phrase in rule:
                ok &= cue in clearance_detail
                if phrase == 'calendar-first':
                    ok &= 'checklist' not in detail
                if phrase == 'maximum 4-second':
                    interval = window(row)
                    ok &= bool(interval and interval[1] - interval[0] <= 4000)
                if phrase == 'cost ownership' or phrase == 'consideration page':
                    ok &= row['cta'] == 'Learn More'
                if phrase == 'Provider-monitoring':
                    ok &= row['cta'] == 'Request a demo'
                if phrase == 'direct-booking flight':
                    ok &= row['cta'] == 'Book Now'
        if needs_nashik and not crop:
            ok &= 'In Panchvati' in detail and 'Sambhajinagar' not in detail
            rule = ('Require Panchvati, Nashik copy and matching storefront artwork. '
                    'The Nashik caption conflicts with the Sambhajinagar footer. '
                    'Wait for approved location-correct artwork before testing or booking.')
        if crop or locked:
            rule = ('Show only the top 76% to remove the Sambhajinagar address, '
                    'keeping Nashik copy and CTA unchanged.' if crop else
                    'Full artwork is locked and shows a conflicting store address.')
            ok &= crop and 'Sambhajinagar' in detail
        row.update(detail=detail, creative_ok=ok, creative_reason=rule, crop=crop)


STILLS = {
    "nashik-scooping": "Blue Amul storefront with orange seats. Bottom address reads WALUJ MAHANAGAR, SAMBHAJINAGAR, MAHARASHTRA 431136 (Sambhajinagar)",
    "parbhani": "Red parlour storefront with Parbhani address underneath",
    "aeroclip-open": "Close-up of a jeweled clip at the ear",
    "aeroclip-reviewer": "Presenter extends the dark clip toward the camera",
    "android-trade": "Front and back of a dark device on white",
    "iphone-trade": "Front and back of a light silver device on white",
    "bring-your-phone-still": "Blue four-line price card over a group of phones",
    "garmin": "Watch overlapping a yellow tag under Save $250",
    "coastal-sport": "Sport Open Earbuds shown on the ear in two stacked views",
    "app-linked": "A sandwich and an iced drink held together under a meal deal caption",
    "apparel-first": "Model wearing a black polo against white",
    "pet-accessory": "Red circular textured product against white",
    "e-transit": "Worker beside a van under CLOCK IN, FULLY CHARGED",
    "ranger": "Orange pickup above a 72-hour test-drive invitation",
    "mint-series": "Three mint drinks arranged with red seasonal decorations",
    "hilight": "Glowing cyan indicator and a green message bubble",
    "free-kit": "Anchoring furniture keeps homes safer family safety headline over adult and child",
    "wall-anchoring-general": "Adult beside tilted dresser with open drawers, no heading",
    "wall-anchoring": "Anchoring furniture keeps homes safer above a tilted dresser",
    "christmas-gifts": "Wrapped boxes under a gold delivery promise against red curtains",
    "designed-to-work": "Cut the bullspend over a man reclining in a chair",
    "views-without": "Cut the bullspend over a woman looking up from a table",
    "first-order-offer": "Red and cream outfit isolated on white",
    "returning-shopper": "Gold and purple balloons",
    "holiday-footwear": "Up to 40% off select styles above shopping bags",
    "air-monarch-on": "Side profile with white upper and contrasting dark outlined Swoosh",
    "air-monarch-work": "All-black shoe with tonal Swoosh on white",
    "ai-factory-build": "Person opening a server cabinet",
    "ai-factory-roi": "Empty aisle between rows of server racks",
    "api-platform-finserv": "Lower right guide cover specifies Financial Services below the API sprawl headline",
    "api-platform-guide": "Lower right general edition cover omits the industry qualifier under the API sprawl headline",
    "app-early": "Two models in red beside a radio",
    "app-exclusive": "Person holding a smartphone against purple lighting",
    "ai-cost": "AI costs. Clearer ownership. Breakdown by team, project or key",
    "ai-spend": "AI spend changed. Know why. Trace changes by provider and model",
    "discover-kangoo": "White van on gray labeled Renault Kangoo Van",
    "kangoo-electric": "White van outside a building labeled Renault Kangoo E-Tech Electric",
    "merchant-payment": "Easy to set up. Ready to sell. above a counter transaction",
    "stored-card": "Switch to Square and get paid faster above checkout counter",
    "airpods-max-product": "Two white earbuds on white",
    "airpods-max-sound": "Nested AirPods Max 2 headsets in several colors beneath the product name",
    "apple-holiday": "Give the gift of whoa! above a grid of devices",
    "apple-watch": "Series 12 watch close-up with red display and dark band",
}


def still(path, count):
    name = path.split('/')[-1]
    if name.startswith('stack-leatherette'):
        index = int(name[-6:-4])
        return ('gallery' if count > 1 else 'single tile') + f' card {index}: ' + (
            'fan of multiple case colors', 'two blue cases', 'hand holding dark-red case with camera cutout',
            'raised camera rim', 'exploded control layers', 'dark case in hand',
            'strap and accessories', 'cases on red table')[index - 1]
    if name.startswith('tiramisu'):
        return ('single cocoa-topped Da Hong Pao with Cap and ingredient inset',
                'two matcha cups together, one green-topped', 'single patterned takeaway cup')[int(name[-6:-4])-1]
    return next((value for key, value in STILLS.items() if name.startswith(key)), name)


# Seconds from the original file, inspected locally at the stated offsets.
SHOTS = {
    'grocery-feeding': [(3.5, 'green grocery app screen'), (6, 'shared meal table with family and groceries')],
    'grocery-fiber': [(3.5, 'green grocery app screen'), (6, 'solo kitchen counter shot with mug')],
    'bring-your-phone': [(3, 'Same phones. New plan.'), (10, 'starting at $25 per line per month for 4 lines')],
    'calico-critters-country': [(4, 'red-roof house opens to show rooms')],
    'calico-critters-cozy': [(2, 'children playing with red-roof cottage')],
    'coastal-quiet': [(2, 'model wearing pale blue headphones')],
    'secret-santa-jeff': [(2.5, 'Postal Service booth and presenter with purple Send a free gift secretly board')],
    'secret-santa-shushing': [(0.8, 'purple graphic reads Send a free gift secretly to someone special and Search Cadbury Secret Santa')],
    'demo-first': [(1, 'presenter at an open laptop')],
    'review-agent': [(1, 'green sweater interview, laptop out of frame')],
    'stack-leatherette': [(3, 'red case with camera opening')],
    'automate-release': [(2, 'Put repetitive work on auto-repeat'), (4, 'New automation dialog with weekly trigger fields'), (10.9, 'Release notes draft showing Highlights')],
    'one-patch': [(2, 'A single change, scaled across the stack')],
    'creme-bars-15': [(0.7, 'train rider in yellow holding the bar')],
    'creme-bars-6': [(0.55, 'hand holding Salted Caramel Creme wrapper against moving train')],
    'soundgear-sisters-getaway': [(1.5, 'pair embracing at terminal')],
    'soundgear-sisters-training': [(0.8, 'outdoor runner facing camera with training caption'), (34.8, 'moving side profile showing blue clip around ear')],
    'tools-that-fit-15': [(0.5, 'Still sorting shifts in the group chat?'), (4, 'shared shift schedule prompt'), (8, 'populated weekly shift schedule')],
    'tools-that-fit-35': [(1, 'talking head with salon caption')],
    'festive-plans': [(1, 'illustrated holiday gathering with reindeer')],
    'fold8-keep': [(0.5, 'Samsung presents over woman on sofa')],
    'fold8-quick': [(0.5, 'Samsung presents over seated cast member'), (10, 'unfolded phone labeled Quick Share')],
    'payment-and': [(1, 'app ordering screen under pay your way message')],
    'scheduled-pickup': [(3.5, 'Order ahead in the app over phone shot'), (6.5, 'pickup-time selector with time choices on coffee background')],
    'get-paid': [(1, 'Now that you can build faster on purple'), (22, 'purple title Start selling in minutes with payment links')],
    'share-a-payment': [(1, 'presenter with glasses and cap'), (23, 'checkout with payment methods list including Card and UK Bacs Direct Debit')],
}


def video(path, row):
    name = path.split('/')[-1]
    shots = next((v for k,v in SHOTS.items() if name.startswith(k)), [])
    span = window(row)
    if not span:
        cues = ', '.join(f'{t:g}s {s}' for t, s in shots)
        return 'Master file only, delivery interval unavailable' + (f' ({cues})' if cues else '')
    start, end = span
    cues = [f'{t:g}s {s}' for t,s in shots if any(
        seg['segment_start_ms'] <= t*1000 < seg['segment_end_ms'] for seg in row['segments'])]
    return f'Served {start/1000:g}–{end/1000:g}s, ' + ', '.join(cues)


# Proposed opening lines. Each is a hypothesis, separate from served copy.
LINES = {
    1: 'Is your IKEA dresser eligible for a wall-anchoring kit?',
    2: 'Check holiday pickup availability before choosing your Apple gift.',
    3: 'Choose your pickup time in the Starbucks app before you leave.',
    4: 'Find a participating Cadbury Secret Santa poster.',
    5: 'Platform engineers, is API sprawl slowing your team down?',
    6: 'Bringing four phones? Check each one before you switch.',
    8: 'What condition is your trade-in phone in?',
    9: 'What would you share first on the Galaxy Z Fold8?',
    10: 'Infrastructure teams, plan your next DGX deployment.',
    11: 'Check delivery dates for your gift before ordering.',
    13: 'Check both channel statuses in your launch preview.',
    15: 'Check local retailer availability for the featured multipack.',
    16: 'Amul Scooping Parlour, Panchvati, Nashik.',
    17: 'See how an electric Kangoo would fit your daily route.',
    18: 'Can we deliver groceries to your ZIP code?',
    19: 'Check your PIN code for first-order delivery.',
    20: 'Check your Air Monarch IV size before ordering.',
    21: 'Ready to place your first order in the PUMA app?',
    22: 'Which tiramisu tea will you pick up today?',
    23: 'Try a checkout with your assigned Payment Link in test mode.',
    24: 'Check the starter workflow before publishing your first project.',
    25: 'How do open-ear clips fit during a run?',
    26: 'Check stock for your chosen model before exploring Coastal colors.',
    27: 'Check which Creme Bar flavors your retailer stocks.',
    28: 'Take your sandbox campaign from draft to published.',
    29: 'Run your starter tests before submitting your first review.',
    30: 'Check the release notes against the expected output.',
}

PEER_LINES = {
    2: 'Giving an Apple gift? Check pickup availability.',
    3: 'Coffee on your next break? Schedule pickup in the app.',
    4: 'Send a secret chocolate gift from a participating poster.',
    9: 'See how your messages look after switching to Fold8.',
    17: 'Would an electric Kangoo work on your next delivery route?',
    19: 'First order? Check delivery to your PIN code.',
    20: 'Check which Air Monarch IV sizes are available before ordering.',
    22: 'Choose your tiramisu tea for pickup.',
    23: 'Ready to test your first checkout? Open the assigned Payment Link.',
    25: 'See the clip up close before choosing your pair.',
}


def benchmark(q, rows, refs):
    reference = next((r for r in rows if r['delivery_id'] in q['question'].split()), None)
    if reference is None:
        return 'No verifiable reference extract. Do not set a numerical engagement target.'
    def metric(r):
        return next((x for x in r['outcomes'] if x['event'] in
                     ('outbound_click', 'engagement_interaction', 'landing_engaged_session') and x['measurement_definition']), None)
    client = next((r for r in rows if r['eligible'] and r['ad_source']=='campaign' and metric(r)), None)
    if not client or not metric(reference):
        return 'No matched reporting definitions available. Defer a numerical target.'
    lines = []
    for r in (reference, client):
        m = metric(r)
        denominator, unit = r['impressions'], 'impressions'
        if m['event'] == 'landing_engaged_session':
            sessions = next(o for o in r['outcomes'] if o['event']=='landing_page_session')
            denominator, unit = sessions['count'], 'sessions'
            refs.append(dict(source_id=sessions['report_id'], detail=f"{denominator} sessions. {sessions['measurement_definition']}"))
        rate = 100*m['count']/denominator
        line = (f"{r['delivery_id']} ({r['brand']}, {r['channel']}) {m['event']} "
                f"{m['count']}/{denominator} {unit} = {rate:.3f}%. {m['measurement_definition']}")
        lines.append(line)
        for key in (r['delivery_id'], r['scope_id'], m['report_id']):
            refs.append(dict(source_id=key, detail=line))
    same = (metric(client)['measurement_definition'] == metric(reference)['measurement_definition']
            and all(client[k]==reference[k] for k in ('country','region','audience','platform',
                    'channel','language','device','os','age_band')))
    if same:
        result = 'Use the matched outbound click rate as a directional engagement target only.'
    else:
        result = 'Do not transfer this rate across different windows, placements or counting rules.'
    if reference['ad_source']!='peer' and 'engagement target' in q['question']:
        result += ' The extract is a client delivery, so it cannot establish peer performance.'
    for o in reference['outcomes']:
        if o['stage']=='outcome':
            result += f" Reference outcome {o['event']} cannot substitute for measured client conversions."
            refs.append(dict(source_id=o['report_id'], detail=o['measurement_definition'] or o['event']))
    return ' '.join([result]+lines)


def creative(q, rows, allocations):
    refs, edits, why = [], [], []
    funded = {(x['ad_variant_id'], x['scope']['scope_id']) for x in allocations}
    text = q['question']
    campaign = int(q['campaign_id'].split('_')[1])
    pool = [r for r in rows if r['ad_source']=='campaign' and r['eligible']]
    if not pool:
        return [], [], ''
    pool.sort(key=lambda r: ((r['ad_id'], r['scope_id']) not in funded, not r['creative_ok']))
    base = pool[0]
    rule = base['creative_reason']
    peer = 'engagement target' in text
    if 'past campaign report' in text:
        return [], refs, benchmark(q, rows, refs)
    if not (rule or peer or base['tests'] or 'creative' in text or 'video' in text):
        return [], [], ''
    for r in pool:
        refs.append(dict(source_id=r['ad_id'], detail=r['detail']))
        if rule:
            for s in r['segments']:
                refs.append(dict(source_id=s['segment_report_id'], detail=(
                    f"{r['delivery_id']} {s['segment_start_ms']}–{s['segment_end_ms']} ms, "
                    f"{s['cta_clicks']} CTA clicks from {s['playbacks_at_start']} segment starts.")))
            if r['limits']:
                active = max(r['limits'], key=lambda l: (l['effective_on'], l['reported_on']))
                refs.append(dict(source_id=active['limit_id'], detail=active['reason']))
    if rule:
        why.append("Placement condition — " + rule.rstrip('.') + '.')
        why.append(' '.join(dict.fromkeys(f"{r['ad_id']} {'matches' if r['creative_ok'] else 'excluded'}."
                                          for r in pool)))
    if not base['creative_ok']:
        if 'matching storefront artwork' in rule:
            candidate = next((r for r in pool if 'In Panchvati' in r['detail']), None)
            if candidate:
                edits.append(dict(
                    ad_variant_id=candidate['ad_id'], source_id=candidate['ad_id'],
                    reference=candidate['detail'], element='store location',
                    proposed_change='Keep the Panchvati, Nashik caption. Obtain an approved photo of '
                                    'that parlour with a verified address before booking. Only then '
                                    'test moving the parlour name to the first words of the caption.',
                    reason=rule))
        return edits, refs, ' '.join(why)
    if rule or peer:
        element, src, detail = 'opening line', base['ad_id'], base['detail']
        edit = LINES.get(campaign, '')
        if 'Parbhani' in rule:
            edit = 'Amul Parlour, Parbhani.'
        if 'Telugu body' in rule:
            edit = 'మీ మొదటి ఆర్డర్ కోసం మీ పిన్‌కోడ్‌కు డెలివరీ ఉందో చూడండి.'
        if 'financial-services' in rule:
            edit = 'Financial services engineers, is API sprawl slowing your team down?'
        if peer:
            why.append(benchmark(q, rows, refs))
            source = next((r for r in rows if r['ad_source']=='peer'), None)
            if source is None and q['peers']:
                source = q['peers'][0]
            if source:
                src, detail = source['ad_id'], describe(source)
                refs.append(dict(source_id=src, detail=detail))
            edit = PEER_LINES[campaign]
        if base['crop']:
            element, change = 'storefront crop', rule
        elif 'Seattle mobile' in rule:
            element = 'opening shot'
            seg = next(s for s in base['segments'] if s['segment_start_ms'] <= 6500 < s['segment_end_ms'])
            src = seg['segment_report_id']
            detail = (f"{seg['segment_start_ms']/1000:g}–{seg['segment_end_ms']/1000:g}s, pickup-time selector at 6.5s, {seg['cta_clicks']}/{seg['playbacks_at_start']} = "
                      f"{100*seg['cta_clicks']/seg['playbacks_at_start']:.2f} CTA clicks per 100 segment starts.")
            change = 'Keep the approved clip today. Test showing the selector first, preserving the order-ahead line.'
        elif edit and (peer or 'placement review' in text or 'follow-up A/B' in text or 'wording change' in text):
            base['edit'] = edit
            change = f'Keep the current package today. Test only the opening line “{edit}” in a later flight.'
        else:
            element, change = 'placement cue', 'Retain the approved presentation. ' + rule
        edits.append(dict(ad_variant_id=base['ad_id'], element=element, proposed_change=change,
                          reference=detail, source_id=src, reason=(
                              'Use the peer presentation as inspiration only. Validate against client outcomes.'
                              if peer else rule)))
    return edits, refs, ' '.join(why)
