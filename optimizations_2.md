# Follow-up Optimization Findings

## Scope and Method

Profiled the current compact search implementation on 2026-11-26 with:

```bash
python -m cProfile -o /tmp/chess-search-profile.out -m scripts.benchmark_search --depth 3 --repeats 1 --warmups 1
```

The run covered the fixed starting, developed, and rook-endgame positions, with opening-book search disabled. cProfile recorded 30,543,760 calls (30,534,066 primitive) in 5.841 seconds. Its instrumented elapsed time is not comparable to the ordinary benchmark; use the profile to rank functions, not to predict production throughput. Function cumulative times below overlap because callers include their callees.

The matching unprofiled depth-4 benchmark (`--depth 4 --repeats 5`, one warmup) evaluated a median 20,757 nodes in 4.605 CPU seconds, or 4,508 nodes/CPU-second. The original pre-optimization baseline was 2,614 nodes/CPU-second and 7.940 CPU seconds for the same node count. The current version is about 72% above that baseline, but about 9.5% below the earlier Phase 1 peak of 4,981 nodes/CPU-second.

## Profile Results

| Function | Calls | Self time | Cumulative time | Readout |
| --- | ---: | ---: | ---: | --- |
| `_search_legal_moves` | 230,026 | 0.209s | 5.644s | Most total cost is producing and validating candidates. |
| `_search_is_square_attacked` | 235,162 | 2.567s | 3.955s | Largest direct hotspot; repeated full-piece scans and ray walks dominate. |
| `_search_make_move` | 235,700 | 0.442s | 0.902s | Reversible updates remain material but are no longer full-board copies. |
| `_search_pseudo_legal_moves` | 234,682 | 0.235s | 0.599s | Candidate generation is the next meaningful target after attacks. |
| `iter_squares` | 8,309,314 | 0.478s | 0.478s | Repeated generator/slot traversal overhead. |
| `_search_piece_side` | 7,916,902 | 0.490s | 0.490s | High-frequency decoding cost. |
| `_search_piece_type` | 4,246,520 | 0.286s | 0.286s | High-frequency decoding cost. |
| `_search_castling_moves` | 8,972 | 0.017s | 0.178s | Its transit-square attack checks account for most cumulative work. |
| `_search_evaluate` | 7,364 | 0.051s | 0.076s | Small share of runtime; incremental material is not a priority yet. |
| `_search_unmake_move` | 235,700 | 0.066s | 0.066s | Restoration itself is now inexpensive. |
| `_search_move` | 46,644 | 0.028s | 0.051s | Move construction is much smaller than attack checking. |

## Phase 4 Assessment

The repository's `backlog/optimization.md` defines Phase 4 as profile-led refinements. It does not define a Phase 5; a repository-wide Markdown search found no Phase 5 options to compare verbatim.

- **Precomputed geometry: strongly useful and first priority.** The attack checker is the dominant measured hotspot. Precompute pawn/knight/king attack origins or targets and per-square slider rays. A target-centric attack routine can inspect a small set of nearby squares and walk outward rays until the first blocker, instead of scanning every piece for every query. Preserve parity tests for blockers, pins, checks, castling transit, and en passant.
- **Bitboards: plausible second experiment, not the first implementation.** Occupancy and attack queries are the hot path, so bitboards could accelerate attack masks and blocker detection. The current results justify a benchmarked prototype after geometry tables, but not a broad rewrite without a direct comparison. Keep the public model unchanged.
- **Packed internal moves: defer.** `_search_move` has only 0.051 seconds cumulative in this profile, far below attack detection. Revisit only if profiling after attack improvements shows `Move` allocation or PV tuple construction has become significant.
- **Incremental material: defer.** Evaluation is only 0.076 seconds cumulative. Maintaining more score invariants would add complexity for a currently small cost.
- **Transposition tables or search-strategy changes: remain out of scope.** They can change node counts and confound representation-only comparisons, as the backlog notes.
- **NumPy: not indicated.** The workload is small, scalar, and branch-heavy; the profile points to Python-level attack traversal, not vectorizable batches.

## Proposed Phase 5

There is no original Phase 5 in the repository plan. If one is added, make it an evidence gate after Phase 4 rather than a presupposed rewrite:

1. Implement target-centric attack checks with precomputed geometry and compare legal-move parity plus the fixed-position benchmark.
2. If attack traversal remains dominant, prototype bitboard occupancy behind the same private search boundary and compare it against the geometry-table version.
3. Re-profile before considering packed moves or incremental evaluation; adopt those only if their measured share warrants their added invariants.

Use the existing depth-4, five-repeat benchmark for throughput comparisons and retain a reproducible profile command. Compare node counts as well as time, since node-count changes can signal a behavior change rather than a faster implementation.
