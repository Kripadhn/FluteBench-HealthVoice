# 1. Extract facts with rules first

**Decision:** the first extractor uses rules, not a language model.

**Why:** it is free, gives the same answer every time and needs no key, so scores can be reproduced by anyone. It also gives a baseline that a language model must beat.

**Cost:** it understands only wording close to these cases. When it cannot read a fact it leaves it out, and the packet goes to a person.
