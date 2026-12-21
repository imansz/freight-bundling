| orders | method | pairs routed | runtime (s) | trucks | cost saving | vs greedy-exhaustive | MIP gap | weight fill |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 500 | greedy-exhaustive | 124,750 | 4.8 | 209 | 37.2% | 100% |  | 33% |
| 500 | greedy | 17,137 | 0.8 | 211 | 35.1% | 94% |  | 32% |
| 500 | optimal-h3 | 17,137 | 1.6 | 203 | 36.6% | 98% | 0.13% | 33% |
| 1,000 | greedy-exhaustive | 499,500 | 19.5 | 378 | 43.6% | 100% |  | 39% |
| 1,000 | greedy | 68,065 | 3.2 | 384 | 41.7% | 96% |  | 38% |
| 1,000 | optimal-h3 | 68,065 | 5.8 | 382 | 43.2% | 99% | 0.57% | 39% |
| 2,000 | greedy-exhaustive | 1,999,000 | 78.3 | 731 | 48.8% | 100% |  | 43% |
| 2,000 | greedy | 281,626 | 12.5 | 736 | 47.3% | 97% |  | 42% |
| 2,000 | optimal-h3 | 281,626 | 34.2 | 736 | 48.9% | 100% | 0.52% | 43% |

Small instances, against the true optimum (every pair and triple):

| orders | method | runtime (s) | trucks | cost saving | share of optimum saving |
|---:|---|---:|---:|---:|---:|
| 40 | greedy | 0.01 | 29 | 9.7% | 71% |
| 40 | optimal-h3 | 0.03 | 28 | 11.7% | 85% |
| 40 | optimal-exhaustive | 2.26 | 25 | 13.6% | 100% |
| 60 | greedy | 0.02 | 36 | 17.5% | 84% |
| 60 | optimal-h3 | 0.09 | 33 | 19.1% | 92% |
| 60 | optimal-exhaustive | 7.70 | 32 | 20.8% | 100% |
