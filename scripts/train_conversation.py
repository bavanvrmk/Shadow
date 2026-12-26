"""Rebuild Shadow's small local intent classifier from 10,000 synthetic requests."""
from collections import defaultdict
from itertools import product
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.agent.conversation import LABELS, WEIGHTS, features, normalize, scores


def phrases(*parts):
    return {" ".join(s.split()) for s in map(" ".join, product(*(p.split("|") for p in parts)))}


def examples():
    checks = (
        phrases("am I|is my voice|is my audio|do I sound|is my speech",
                "audible|clear|loud enough|coming through|coming through clearly|audible to you")
        | phrases("can you|could you|do you|did you|are you able to|can you still",
                  "hear me|hear my voice|hear what I'm saying|hear my words|hear this|hear my audio",
                  "|clearly|okay|at all|properly|well|loud and clear|now")
        | phrases("is my mic|is my microphone|is the microphone|is the mic|is my audio",
                  "working|on|coming through|picking me up|working properly|clear")
        | phrases("are you|is Shadow", "listening|listening to me|hearing me|picking me up")
        | {"mic check", "microphone check", "testing my mic", "do you hear me", "am I too quiet",
           "how do I sound", "how does my voice sound", "you hear me", "am I audible or not",
           "am I audible yes or no", "can my voice be heard", "is this thing on", "testing one two three"}
    )
    checks = {x for x in checks if not x.startswith(("do I sound coming", "do I sound audible to"))}
    mic = phrases("|hello|hey|just checking|quick question|tell me|hi|okay|sorry|so|one second",
                  "|".join(sorted(checks)), "|now|right now|today|this time|from here|or not")
    topics = (
        "ocean currents|solar power|evolution|gravity|an eclipse|a rainbow|black holes|the water cycle|"
        "a computer chip|memory|wireless charging|a camera|cloud storage|electric cars|photography|"
        "sustainable farming|sound waves|a guitar|classical music|a symphony|poetry|a short story|"
        "ancient history|a democracy|a satellite|the solar system|a language model|a database|"
        "software testing|time management|leadership|teamwork|critical thinking|creative writing|"
        "a neural network|the internet|a solar cell|a telescope|a battery|a thunderstorm|"
        "machine learning|a compiler|a robot|a volcano|a musical instrument|a smartphone"
    )
    chat = (
        phrases("explain|tell me about|help me understand|what do you know about|could you explain|"
                "give me an example of|tell me a fact about|what is interesting about|teach me about|"
                "can you describe|how would you describe|what's so special about|what can I learn about",
                topics, "|in simple terms|briefly|for a beginner|using an analogy|in two sentences|"
                "with an example|like I'm ten|in plain English|in a fun way")
        | phrases("tell me|can you tell me|give me|I'd like|let's hear|how about",
                  "a joke|a riddle|a story|a fun fact|a poem|a quote|a pun|a song idea",
                  "|about cats|about college|about school|about animals|about space|about computers|"
                  "about friends|about food|about music|about robots")
        | phrases("I'm|I feel|I've been feeling|I'm feeling|I'm a little|I'm really|I am",
                  "happy|tired|anxious|sad|bored|upset|excited|curious|stressed|confused|lost|lonely",
                  "|today|lately|about tomorrow|this week|this morning|right now|after my exam|tonight")
        | phrases("let's talk about|what do you think about|can we talk about|what's your opinion on|"
                  "what are the benefits of|how do you feel about|what do you like about",
                  "learning|reading|cooking|singing|writing|drawing|running|studying|dancing|traveling|coding",
                  "|together|for fun|alone|with friends|every day|in the morning|at night|as a hobby")
        | phrases("|hey|hi|hello|so|okay|well|by the way|thanks",
                  "how are you|how are you doing|what's up|who are you|what can you do|are you there|"
                  "how's it going|what's your name|are you busy|are you awake|are you free|can we chat|"
                  "how was your day|what should I call you|can I ask you something|what are you doing|"
                  "what do you mean|tell me more|why is that|what about you|can you help me|let's chat")
    )
    tasks = (
        phrases("|can you|could you|please|hey|I want you to|would you|will you|go ahead and",
                "open|start|launch|close|focus|switch to|find|bring up|go to",
                "Spotify|WhatsApp|Notepad|Paint|the browser|Calculator|Explorer|Chrome|Word|"
                "my email|the intranet|my notes|Settings|Zoom|Teams|PowerPoint|the calendar|"
                "my timetable|Discord|the chat|the class group|the downloads folder",
                "|for me|now|please|again")
        | phrases("|can you|please|could you|would you|help me",
                  "send|type|copy|paste|save|write|search for|look up|find|draft|forward|share",
                  "hello|how are you|can you hear me|a joke|a story|a report|am I audible|this|"
                  "my notes|the last message|the meeting link|a summary|a reminder|the answer",
                  "|in the chat|in WhatsApp|in Word|on my screen|for Alex|in Notepad")
        | phrases("can|could|did|do|will",
                  "they|others|my friends|the participants|people|everyone|my classmates|my teacher",
                  "hear me|hear my voice|hear my audio|hear the music|hear us",
                  "|on the call|in Teams|in the meeting|on Zoom|clearly")
        | phrases("am I audible|can you hear me|is my voice clear|is my mic working",
                  "in Zoom|on the call|on Discord|in the recording|to other people|in my meeting")
        | phrases("|can you|please|could you|would you|help me",
                  "check|read|show|summarize|inspect|describe|review|look at",
                  "my screen|today's classes|my timetable|my messages|the active chat|the current tab|"
                  "my files|my calendar|my WhatsApp updates|my downloads|this window|my notifications")
    )
    return {"mic":mic, "chat":chat, "task":tasks}


def dataset():
    rng = random.Random(413)
    train, test = [], []
    counts = {"mic":2000, "chat":4000, "task":4000}
    for label, items in examples().items():
        items = sorted({normalize(s) for s in items})
        rng.shuffle(items)
        n = counts[label]
        # Cover the short core prompts as well as longer combinations.
        items.sort(key=lambda s: len(s.split()) > 4)
        train.extend((s,label) for s in items[:n])
        test.extend((s,label) for s in items[n:n+n//10])
    assert len(train) == 10000 and len(test) == 1000
    assert len({s for s,_ in train+test}) == 11000
    return train,test


def train_classifier(rows):
    # Averaged multiclass perceptron. Only sparse word and word-pair weights
    # ship with the app. No runtime training or saved user conversations.
    rng = random.Random(517)
    weights, totals = (defaultdict(lambda:[0]*len(LABELS)) for _ in range(2))
    last = defaultdict(int)
    step = 0
    for _ in range(6):
        rng.shuffle(rows)
        for text,label in rows:
            step += 1
            values = scores(text, weights)
            target = LABELS.index(label)
            other = max((i for i in range(len(LABELS)) if i != target), key=values.__getitem__)
            if values[target] - values[other] >= 4:
                continue
            for token in features(text):
                for i,w in enumerate(weights[token]):
                    totals[token][i] += (step-last[token])*w
                last[token] = step
                weights[token][target] += 1
                weights[token][other] -= 1
    return {t:[round((totals[t][i]+(step-last[t])*w)/step, 2) for i,w in enumerate(row)]
            for t,row in weights.items() if any(row) or any(totals[t])}


if __name__ == "__main__":
    train, test = dataset()
    model = train_classifier(train)
    correct = sum(LABELS[max(range(len(LABELS)), key=scores(s,model).__getitem__)] == label
                  for s,label in test)
    print(f"Training: {len(train)} unique synthetic prompts. Held-out synthetic predictions: {correct}/{len(test)}.")
    WEIGHTS.write_text(json.dumps(model, sort_keys=True, indent=None, separators=(",", ":"))+"\n", encoding="utf-8")
