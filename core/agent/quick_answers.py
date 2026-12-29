"""Exact read-only tools. Unknown, compound and ambiguous requests stay with the planner."""
from datetime import datetime
from fractions import Fraction
import re


def clock(question):
    now = datetime.now().astimezone()
    if question in {"what time is it", "what time is it now", "what's the time", "current time", "tell me the time"}:
        return "It's " + now.strftime("%I:%M %p").lstrip("0") + "."
    if question in {"what day is it", "what day is it today", "what's today's date",
                    "what is today's date", "what is the date today", "today's date"}:
        return f"Today is {now:%A, %B} {now.day}, {now.year}."


NUMBER = r"-?\d{1,12}(?:\.\d{1,6})?"
EXPRESSION = re.compile(
    rf"(?:(?:calculate|what is|what's)\s+)?({NUMBER})\s*"
    rf"(\+|plus|-|minus|times|multiplied by|×|\*|divided by|/|% of|percent of)\s*({NUMBER})"
)


def arithmetic(question):
    match = EXPRESSION.fullmatch(question)
    if not match:
        return
    a, op, b = match.groups()
    x, y = Fraction(a), Fraction(b)
    if op in ("+", "plus"):
        answer = x + y
    elif op in ("-", "minus"):
        answer = x - y
    elif op in ("divided by", "/"):
        if not y:
            return "Division by zero is undefined."
        answer = x / y
    elif op in ("% of", "percent of"):
        answer = x * y / 100
    else:
        answer = x * y
    # Keep recurring decimals exact and never round large integers via float.
    scaled = answer * 10**14
    if scaled.denominator == 1 and answer.denominator != 1:
        digits = str(abs(scaled.numerator)).zfill(15)
        answer = ("-" if answer < 0 else "") + digits[:-14] + "." + digits[-14:].rstrip("0")
    return f"The answer is {answer}."


def resolve(request):
    question = " ".join(request.lower().replace("’", "'").split()).rstrip("?! .")
    for tool, name in ((clock, "Local clock"), (arithmetic, "Exact arithmetic")):
        result = tool(question)
        if result:
            return result, name
