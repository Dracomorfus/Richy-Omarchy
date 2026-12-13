"""Public first-page Chicago-area listing checks."""
FIELDS = ["item", "title", "price", "city", "state"]


def grade(result):
    if not isinstance(result, dict):
        return "missing_evidence", []
    if result.get("wall"):
        return "blocked", []
    if result.get("ok") is not True:
        reason = result.get("class")
        return reason if reason in ("drift", "timeout", "learning_failed", "transport_error",
                                    "blocked", "pending", "unavailable") else "failed", []
    data = result.get("data")
    if not isinstance(data, dict) or data.get("columns") != FIELDS or not isinstance(data.get("rows"), list):
        return "schema_changed", []
    if not data["rows"]:
        return "unverified_empty", []
    cards, seen = [], set()
    for row in data["rows"]:
        if (not isinstance(row, list) or len(row) != len(FIELDS)
                or not all(isinstance(x, str) and x.strip() for x in row)
                or not row[0].isascii() or not row[0].isdigit()):
            return "incomplete", []
        item, title, price, city, state = row
        if item in seen:
            return "duplicate", []
        seen.add(item)
        if state not in {"IL", "IN", "WI"}:
            return "wrong_region", []
        cards.append(dict(item=item, title=title, price="Free" if price == "$0" else price,
                          city=city, state=state, url=f"https://www.facebook.com/marketplace/item/{item}/"))
    return "pass", cards
