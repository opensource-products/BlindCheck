<!-- blindcheck:requirements -->
### 📋 Blindcheck: proposed requirements
Please review. Reply **`/confirm`** to lock them, or answer the questions (one per line, e.g. `R2: \`parse("")\` raises \`ValueError\``).

| ID | Requirement | Testable | Examples |
|---|---|---|---|
| R1 | Doubles: `double(2)` returns `4` | ✅ | `double(2)` returns `4` |
| R2 | Pipes \| in text: `f("a\|b")` returns `"a\|b"` | ✅ | `f("a\|b")` returns `"a\|b"` |
| R3 | Rejects strings: `double("a")` raises `TypeError` | ✅ | `double("a")` raises `TypeError` |
| R4 | Big numbers work | ⚠️ no | — |
| R5 | `g(1) == 2` | ✅ | `g(1)` returns `2` |
| R6 | `h()` should return `None` | ✅ | `h()` returns `None` |

**Open questions**
- R4: what is a concrete example? Reply as `R4: \`call(args)\` returns \`value\``.

**Not automatically verifiable** (left to human review)
- Should feel fast and intuitive

_Requirements marked ⚠️ will be reported as **could not verify** unless you add an example._
