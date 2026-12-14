"""Synthetic challenge families. Each item has an independently enumerated call set."""
import random
from itertools import product


def generate(flatten):
    rng = random.Random(20261213)
    cities = "Oslo Lima Kyoto Bergen Quito Lyon Dublin Perth Boston Leeds Delft Turin Prague Milan".split()
    items = []

    def add(group, variant, query, name, fields, answers, history=None):
        properties = {}
        for key, spec in fields.items():
            kind, description, *options = spec
            properties[key] = dict(type=kind, description=description)
            if options:
                properties[key]["enum"] = options
        schema = dict(type="object", properties=properties, required=list(fields))
        tools = flatten([dict(name=name, description="One operation per call.", parameters=schema)])
        task = dict(id=f"challenge_{len(items):03}", group=group, variant=variant,
                    query=query, available_tools=tools)
        if history:
            task["history"] = history
        gold = [{name: {k: [v] for k, v in zip(fields, answer, strict=True)}} for answer in answers]
        items.append((task, gold))

    for n in range(30):
        a, b, c = rng.sample(cities, 3)
        x, y, z = rng.sample(["opera", "jazz", "folk", "rock", "blues", "pop"], 3)
        choices = [
            (f"Find {x} and {y} concerts in each of {a}, {b} and {c}.", list(product([a,b,c],[x,y]))),
            (f"Find concerts in {a}, {b} and {c}, for {x}, {y} and {z} respectively.", [(a,x),(b,y),(c,z)]),
            (f"Check {x} and {y} in both {a} and {b}, except skip {y} in {b}.", [(a,x),(a,y),(b,x)]),
            (f"In {a} look for {x} only. In {b} and {c} include both {y} and {z}.", [(a,x),(b,y),(b,z),(c,y),(c,z)]),
            (f"Find {z} in {a} and {b}. Also include {x} in {a}. Do not duplicate the {a} {z} search.", [(a,z),(b,z),(a,x)])]
        query, answers = choices[n % len(choices)]
        add("coverage", n % 5, query, "events.find", {"city":("string","City"),"genre":("string","One genre")}, answers)

    for n in range(10):
        a, b = rng.sample(cities, 2)
        src = f"{137+n} Oak St, Apt 0{n}, {a}"
        dst = f"{91-n} West Rd, Unit {n+1}B, {b}"
        code = f"00{rng.randrange(1000,9999)}"
        query = (f'Send parcel {code} to "{dst}" from "{src}".' if n%2 else
                 f'Collect parcel {code} at "{src}" and deliver it to "{dst}".')
        add("data","address",query,"parcel.quote",{"origin":("string","Exact pickup address"),
            "destination":("string","Exact delivery address"),"parcel_id":("string","Preserve all digits")},[(src,dst,code)])
        feet, inches = rng.randrange(4,8), n+1
        add("data","length",f"Record two panel lengths in order: {feet} feet {inches} inches and {feet+1} feet {11-inches} inches.",
            "panel.record",{"position":("integer","One-based position"),"length":("integer","Total inches")},
            [(1,feet*12+inches),(2,(feet+1)*12+11-inches)])
        bp = 125 + n*25
        add("data","ratio",f"Apply a {bp/100:g}% discount and a {bp+37} basis point fee to account {code}.",
            "billing.preview",{"account_id":("string","Exact ID"),"discount":("number","Decimal fraction"),
            "fee":("number","Decimal fraction")},[(code,bp/10000,(bp+37)/10000)])

    for n in range(10):
        a, b = rng.sample(cities,2)
        add("format","date",f"Schedule a visit to {a} on March {n+1}, 2027 at {n+1}:05 PM.",
            "visit.plan",{"city":("string","Destination"),"date":("string","YYYY-MM-DD"),"time":("string","24-hour HH:MM")},
            [(a,f"2027-03-{n+1:02}",f"{n+13}:05")])
        add("format","expression",f"Store the expression {n+2}x^3 - {n+1}x^2 + 5 without simplification.",
            "formula.store",{"expression":("string","Python notation, explicit * and **, retain input spacing")},
            [(f"{n+2}*x**3 - {n+1}*x**2 + 5",)])
        for variant in range(2):
            periods = ["morning","evening"] if variant else ["evening","morning"]
            query = (f"Reserve {a} for the {periods[0]}, {b} for the {periods[1]}. "
                     f"Use quiet seating only in {b}. Ignore the usual afternoon slot.")
            add("constraint",variant,query,"seat.hold",{"city":("string","City"),
                "period":("string","Usual slot is afternoon","morning","afternoon","evening"),
                "quiet":("boolean","Quiet seating requested")},[(a,periods[0],False),(b,periods[1],True)])

    for n in range(30):
        a,b,c = rng.sample(cities,3)
        records = [dict(city=city, ref=f"R-{rng.randrange(10000,99999)}-{j}", price=price,
                        available=j!=1) for j,(city,price) in enumerate(zip([a,b,c],rng.sample(range(20,90),3)))]
        rng.shuffle(records)
        valid = [x for x in records if x["available"]]
        requests = [(f"Hold the available option in {c}.", [x for x in valid if x["city"]==c]),
                    ("Hold the least expensive available option.", [min(valid,key=lambda x:x["price"])]),
                    ("Place a hold on every available option.", valid)]
        query, chosen = requests[n%3]
        add("dependency",n%3,query,"offer.hold",{"ref":("string","Use the reference from the returned offer")},
            [(x["ref"],) for x in chosen],[dict(role="tool",name="offer.search",result=records)])
    for n in range(20):
        a,b,c = rng.sample(cities,3)
        qty = 2+n%5
        revisions = [(f"Replace {a} with {c}. Keep both quantities.",[(c,qty),(b,1)]),
                     (f"Cancel {b} and increase {a} by one.",[(a,qty+1)]),
                     (f"Swap the quantities for {a} and {b}.",[(a,1),(b,qty)]),
                     (f"Add {c} with the same quantity as {a}, then remove {a}.",[(b,1),(c,qty)])]
        query, answers = revisions[n%4]
        add("revision",n%4,query+" Submit only the complete revised order.","order.submit",
            {"city":("string","Destination"),"quantity":("integer","Final quantity")},answers,
            [dict(role="user",content=f"Draft an order of {qty} units for {a} and one for {b}."),
             dict(role="assistant",content="Draft ready. Nothing submitted yet.")])
    return items
