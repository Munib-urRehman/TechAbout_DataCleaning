import csv
import sys
import calendar
from datetime import date

VALID_STATUSES = ["active", "cancelled", "suspended", "expired"]
USD_TO_PKR = 278.50  
MAX_DAY_OVERFLOW = 8   

#small helper functions 

def clean_domain(text):
    text = text.strip().lower()
    if text.startswith("http://"):
        text = text[7:]
    if text.startswith("https://"):
        text = text[8:]
    if text.startswith("www."):
        text = text[4:]
    if "/" in text:
        text = text.split("/")[0]
    return text

def parse_amount(text):
    text = text.strip()
    if text == "":
        return None, "PKR"

    currency = "PKR"
    negative = False

    if "$" in text:
        currency = "USD"
        text = text.replace("$", "")

    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    text = text.replace("Rs.", "").replace("Rs", "").replace("RS", "")
    text = text.replace("PKR", "").replace("pkr", "")
    text = text.replace(",", "")
    text = text.replace("/-", "")
    text = text.strip()

    if text.startswith("-"):
        negative = True
        text = text[1:].strip()

    if text == "":
        return None, currency

    try:
        value = float(text)
    except ValueError:
        return None, currency

    if negative:
        value = -value

    return value, currency

def try_make_date(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None

def parse_date(text):
    text = text.strip()
    pieces = text.split("/")
    if len(pieces) != 3:
        return None, None

    try:
        first = int(pieces[0])
        second = int(pieces[1])
        year = int(pieces[2])
    except ValueError:
        return None, None

    note = None
    if first > 12 and second <= 12:
        day, month = first, second
    elif second > 12 and first <= 12:
        day, month = second, first
    elif first <= 12 and second <= 12:
        day, month = first, second   
        note = "ambiguous date, assumed DD/MM/YYYY"
    else:
        return None, None 

    result = try_make_date(year, month, day)
    if result is not None:
        return result, note

    days_this_month = calendar.monthrange(year, month)[1]
    overflow = day - days_this_month
    if 0 < overflow <= MAX_DAY_OVERFLOW:
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1
        result = try_make_date(next_year, next_month, overflow)
        if result is not None:
            note = "day " + str(day) + " does not exist, rolled forward to " + result.isoformat()
            return result, note

    return None, None


#  step 1: read the raw file 

def read_raw_rows(filename):
    rows = []
    issues = []
    total_seen = 0

    with open(filename, newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        expected_columns = len(header)
        amount_column = header.index("amount")

        for raw_row in reader:
            if len(raw_row) == 0 or all(cell.strip() == "" for cell in raw_row):
                continue  
            total_seen += 1

            if len(raw_row) == expected_columns:
                rows.append(raw_row)

            elif len(raw_row) == expected_columns + 1:
                fixed_amount = raw_row[amount_column] + "," + raw_row[amount_column + 1]
                fixed_row = raw_row[:amount_column] + [fixed_amount] + raw_row[amount_column + 2:]
                issues.append([
                    raw_row[0], "amount", fixed_amount,
                    "row had an extra column, probably a comma inside the amount",
                    "merged the two pieces back together",
                ])
                rows.append(fixed_row)

            else:
                record_id = raw_row[0] if raw_row else "UNKNOWN"
                issues.append([
                    record_id, "row", ",".join(raw_row),
                    "row has the wrong number of columns",
                    "could not fix it, row dropped",
                ])

    return rows, issues, total_seen

#  step 2: clean each row 

def clean_one_row(raw_row, issues):
    record_id = raw_row[0]
    customer_id = raw_row[1].strip()
    domain_raw = raw_row[2]
    service = raw_row[3].strip()
    cycle_raw = raw_row[4]
    amount_raw = raw_row[5]
    reg_raw = raw_row[6]
    ren_raw = raw_row[7]
    status_raw = raw_row[8]
    email_raw = raw_row[9]

    # domain
    domain = clean_domain(domain_raw)
    if domain != domain_raw.strip().lower():
        issues.append([record_id, "domain", domain_raw,
                        "domain was not in a clean format",
                        "cleaned up to " + domain])

    cycle = None
    try:
        cycle = int(cycle_raw.strip())
        if cycle <= 0:
            cycle = None
    except ValueError:
        cycle = None
    if cycle is None:
        issues.append([record_id, "billing_cycle", cycle_raw,
                        "billing cycle is not a valid whole number",
                        "row dropped"])
        return None

    reg_date, reg_note = parse_date(reg_raw)
    ren_date, ren_note = parse_date(ren_raw)
    if reg_date is None or ren_date is None:
        issues.append([record_id, "dates", reg_raw + " / " + ren_raw,
                        "date could not be understood",
                        "row dropped"])
        return None
    if reg_note:
        issues.append([record_id, "registered_on", reg_raw, reg_note, "kept, flagged for review"])
    if ren_note:
        issues.append([record_id, "renews_on", ren_raw, ren_note, "kept, flagged for review"])

    if ren_date < reg_date:
        reg_date, ren_date = ren_date, reg_date
        issues.append([record_id, "dates", reg_raw + " / " + ren_raw,
                        "renewal date was before the registration date",
                        "looked like the two dates were swapped by mistake, so swapped them back"])

    amount, currency = parse_amount(amount_raw)
    amount_missing = False
    if amount is None:
        amount_missing = True
        issues.append([record_id, "amount", amount_raw,
                        "amount is missing or could not be read",
                        "will try to estimate it from similar rows later"])
    else:
        if currency == "USD":
            amount = round(amount * USD_TO_PKR, 2)
            issues.append([record_id, "amount", amount_raw,
                            "amount was given in USD, not PKR",
                            "converted to PKR using a fixed rate of " + str(USD_TO_PKR)])
        if amount < 0:
            issues.append([record_id, "amount", amount_raw,
                            "amount is negative, this looks like a refund",
                            "kept as a negative number, flagged, not counted as a renewal"])


    status = status_raw.strip().lower()
    if status not in VALID_STATUSES:
        issues.append([record_id, "status", status_raw,
                        "status is not one of the allowed values",
                        "set to 'active' as a safe default"])
        status = "active"

    email = email_raw.strip()
    if email == "":
        issues.append([record_id, "contact_email", email_raw, "email is missing", "kept blank, flagged"])
    elif "@" not in email or "." not in email.split("@")[-1]:
        issues.append([record_id, "contact_email", email_raw, "email does not look valid", "kept as is, flagged"])

    return {
        "record_id": record_id,
        "customer_id": customer_id,
        "domain": domain,
        "service": service,
        "cycle": cycle,
        "amount": amount,
        "amount_missing": amount_missing,
        "reg_date": reg_date,
        "ren_date": ren_date,
        "status": status,
        "email": email,
    }

#  step 3: fill in missing amounts using similar rows 

def fill_missing_amounts(records, issues):
    still_good = []
    for r in records:
        if not r["amount_missing"]:
            still_good.append(r)
            continue

        total = 0
        count = 0
        for other in records:
            if other is r or other["amount_missing"]:
                continue
            if other["amount"] < 0:
                continue 
            if other["service"] == r["service"] and other["cycle"] == r["cycle"]:
                total += other["amount"]
                count += 1

        if count == 0:
            issues.append([r["record_id"], "amount", "",
                            "amount missing and no similar rows to estimate from",
                            "row dropped"])
            continue

        average = round(total / count, 2)
        r["amount"] = average
        issues.append([r["record_id"], "amount", "",
                        "amount was missing from the export",
                        "estimated as " + str(average) + " PKR, the average of " + str(count) +
                        " similar '" + r["service"] + "' rows. This is a guess, not a confirmed"
                        " price - flagged for manual billing confirmation."])
        still_good.append(r)

    return still_good

#  step 4: remove duplicate rows 

def remove_duplicates(records, issues):
    groups = {}
    for r in records:
        key = (r["customer_id"], r["domain"], r["service"], r["cycle"], r["reg_date"], r["ren_date"])
        if key not in groups:
            groups[key] = []
        groups[key].append(r)

    ids_in_any_group = []
    for key, group in groups.items():
        if len(group) >= 2:
            for g in group:
                ids_in_any_group.append(g["record_id"])

    to_drop = []

    for key, group in groups.items():
        if len(group) < 2:
            continue

        amounts_seen = set(g["amount"] for g in group)

        if len(amounts_seen) == 1:
            keeper = group[0]
            for g in group[1:]:
                to_drop.append(g)
                issues.append([g["record_id"], "row", "",
                                "exact duplicate of " + keeper["record_id"],
                                "dropped, kept " + keeper["record_id"]])
            continue

        total = 0
        count = 0
        for other in records:
            if other["record_id"] in ids_in_any_group:
                continue  
            if other["service"] == group[0]["service"] and other["cycle"] == group[0]["cycle"]:
                total += other["amount"]
                count += 1

        if count == 0:
            for g in group:
                to_drop.append(g)
                issues.append([g["record_id"], "amount", str(g["amount"]),
                                "duplicate with conflicting amount, no similar rows to check against",
                                "dropped, needs manual review"])
            continue

        average = total / count
        closest = group[0]
        closest_gap = abs(group[0]["amount"] - average)
        for g in group[1:]:
            gap = abs(g["amount"] - average)
            if gap < closest_gap:
                closest = g
                closest_gap = gap

        for g in group:
            if g is closest:
                continue
            to_drop.append(g)
            issues.append([g["record_id"], "amount", str(g["amount"]),
                            "duplicate of " + closest["record_id"] + " but amount does not match "
                            "(" + str(g["amount"]) + " vs " + str(closest["amount"]) + ")",
                            "dropped, kept " + closest["record_id"] + " because " + str(closest["amount"]) +
                            " is closer to the average price of " + str(round(average, 2)) + " PKR for similar rows"])

    return [r for r in records if r not in to_drop]


#  step 5: write the output files 

def write_clean_csv(records):
    with open("clean.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["record_id", "customer_id", "domain", "service",
                          "billing_cycle_months", "amount_pkr", "registered_on",
                          "renews_on", "status", "contact_email"])
        for r in records:
            writer.writerow([
                r["record_id"], r["customer_id"], r["domain"], r["service"],
                r["cycle"], r["amount"],
                r["reg_date"].isoformat(), r["ren_date"].isoformat(),
                r["status"], r["email"],
            ])


def write_issues_csv(issues):
    with open("issues.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["record_id", "field", "raw_value", "problem", "action_taken"])
        for issue_row in issues:
            writer.writerow(issue_row)


def print_summary(records, total_rows_in):
    kept = len(records)
    dropped = total_rows_in - kept

    print("=" * 50)
    print("SUMMARY")
    print("=" * 50)
    print("rows in file:", total_rows_in)
    print("rows kept:", kept)
    print("rows dropped:", dropped)

    totals = {}
    for r in records:
        totals[r["status"]] = totals.get(r["status"], 0) + r["amount"]

    print("totals by status:")
    for status in sorted(totals.keys()):
        print(" ", status, "->", round(totals[status], 2), "PKR")
    print("=" * 50)

#  main 

def main():
    if len(sys.argv) != 2:
        print("Usage: python clean.py renewals_raw.csv")
        sys.exit(1)

    filename = sys.argv[1]
    raw_rows, issues, total_rows_in = read_raw_rows(filename)

    records = []
    for raw_row in raw_rows:
        cleaned = clean_one_row(raw_row, issues)
        if cleaned is not None:
            records.append(cleaned)

    records = fill_missing_amounts(records, issues)
    records = remove_duplicates(records, issues)

    write_clean_csv(records)
    write_issues_csv(issues)
    print_summary(records, total_rows_in)


if __name__ == "__main__":
    main()