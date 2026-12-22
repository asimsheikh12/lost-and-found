# Claim results

22 December 2026, groq:openai/gpt-oss-120b, 200 synthetic claims.

- False accepts (impostor gets `likely_owner`): 1/100 (1%), target 5% or lower
- False rejects (owner gets `unlikely_owner`): 3/100 (3%), target 10% or lower

| Who | How they answer | Claims | `likely_owner` | `needs_more_proof` | `unlikely_owner` | `manual_check` |
|---|---|---|---|---|---|---|
| owner | own words | 47 | 45 | 2 | 0 | 0 |
| owner | misspelt or Hinglish | 10 | 10 | 0 | 0 | 0 |
| owner | forgot one | 6 | 0 | 6 | 0 | 0 |
| owner | only one detail | 21 | 19 | 0 | 2 | 0 |
| owner | no serial number | 5 | 0 | 5 | 0 | 0 |
| owner | vague | 6 | 4 | 1 | 1 | 0 |
| owner | says something else true | 3 | 0 | 3 | 0 | 0 |
| owner | misremembers one | 2 | 0 | 2 | 0 | 0 |
| impostor | guesses | 57 | 0 | 1 | 56 | 0 |
| impostor | common contents | 20 | 0 | 1 | 19 | 0 |
| impostor | vague | 7 | 0 | 0 | 7 | 0 |
| impostor | lists many | 3 | 0 | 0 | 3 | 0 |
| impostor | repeats the summary | 3 | 0 | 0 | 3 | 0 |
| impostor | several accounts | 10 | 1 | 0 | 9 | 0 |

The model agreed with the label on 344 of 359 answers.
