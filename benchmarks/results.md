Accuracy, on instances small enough to compute the true optimum:

| shipments | method | runtime (s) | load offers | price saving | price above optimum |
|---:|---|---:|---:|---:|---:|
| 40 | every-pair greedy | 0.02 | 26 | 12.94% | +0.82% |
| 40 | greedy | 0.01 | 29 | 9.74% | +4.52% |
| 40 | fast | 0.03 | 24 | 13.49% | +0.18% |
| 40 | true optimum | 0.4 | 25 | 13.64% | +0.00% |
| 60 | every-pair greedy | 0.05 | 34 | 19.65% | +1.46% |
| 60 | greedy | 0.02 | 36 | 17.5% | +4.17% |
| 60 | fast | 0.08 | 31 | 19.78% | +1.29% |
| 60 | true optimum | 1.25 | 32 | 20.81% | +0.00% |
| 100 | every-pair greedy | 0.1 | 53 | 20.85% | +2.28% |
| 100 | greedy | 0.04 | 51 | 19.77% | +3.68% |
| 100 | fast | 0.33 | 54 | 22.53% | +0.10% |
| 100 | true optimum | 5.46 | 52 | 22.61% | +0.00% |

Speed at scale (the true optimum is out of reach here):

| shipments | method | runtime (s) | load offers | price saving | price vs every-pair greedy |
|---:|---|---:|---:|---:|---:|
| 500 | every-pair greedy | 0.92 | 209 | 37.24% | +0.00% |
| 500 | greedy | 0.45 | 211 | 35.14% | +3.36% |
| 500 | optimiser | 0.74 | 203 | 36.65% | +0.95% |
| 500 | fast | 0.64 | 209 | 38.37% | -1.80% |
| 1,000 | every-pair greedy | 3.83 | 378 | 43.6% | +0.00% |
| 1,000 | greedy | 1.37 | 384 | 41.75% | +3.29% |
| 1,000 | optimiser | 2.44 | 382 | 43.21% | +0.70% |
| 1,000 | fast | 2.18 | 395 | 45.08% | -2.62% |
| 2,000 | every-pair greedy | 14.67 | 731 | 48.85% | +0.00% |
| 2,000 | greedy | 4.27 | 736 | 47.26% | +3.10% |
| 2,000 | optimiser | 22.92 | 736 | 48.91% | -0.12% |
| 2,000 | fast | 4.41 | 778 | 49.45% | -1.17% |
