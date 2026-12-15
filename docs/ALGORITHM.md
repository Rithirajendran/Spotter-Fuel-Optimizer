# Fuel Optimization Algorithm Specification

## 1. Problem Formulation

Given a driving route of total length $D > 0$ miles and a sequence of $N$ candidate fuel stations within the configurable route corridor (default $25$ miles), each station $i \in \{1, \dots, N\}$ is mapped onto the route geometry to obtain its monotonic route progress $p_i \in [0, D]$ miles and retail price $c_i > 0$ USD/gallon.

### Vehicle Constants

- **Maximum driving range**: $R = 500$ miles
- **Fuel efficiency**: $E = 10$ miles per gallon (MPG)

### Empty-Start & Exact-Segment Purchase Model

1. The vehicle starts at route position $0$ with an **empty usable tank**.
2. The vehicle must make an **initial fuel purchase** at an eligible origin-area station $s_1$ (specifically, within `max_origin_detour_miles = 25.0` of route start $0$, with tie-breaking favoring reachable stations along the initial corridor).
3. At each selected fueling stop $s_k$ (for $k = 1, \dots, m$), the driver buys **exact fuel** needed to reach the next selected stop $s_{k+1}$ (or the destination $D$ when $k = m$):
   $$\text{segment\_miles}_k = p_{\text{next}} - p_{s_k}$$
   $$\text{segment\_gallons}_k = \frac{\text{segment\_miles}_k}{E}$$
   $$\text{segment\_cost}_k = \text{segment\_gallons}_k \times c_{s_k}$$
   where $0 \le \text{segment\_miles}_k \le R$ ($500$ miles).

### Total Trip Accounting Consistency

Because the starting purchase begins from route progress $p_{s_1}$ while the trip length is $D$ miles, the solver attributes the initial $p_{s_1}$ miles covered by the origin-area station to that first purchase segment (`segment_start_miles = 0.0`, `segment_end_miles = p_{s_2}` or $D$ when single-segment), so:

$$\sum_{k=1}^{m} \text{segment\_miles}_k = D$$
$$\sum_{k=1}^{m} \text{segment\_gallons}_k = \frac{D}{E}$$

Total purchased fuel therefore equals total modeled consumption. Monetary costs are accumulated using `decimal.Decimal` internally and rounded to two decimal places (`ROUND_HALF_UP`) at the API presentation boundary.

---

## 2. Dynamic Programming Formulation

Let ordered candidate stations be sorted ascending by `(route_progress_miles, retail_price, source_station_id, station_id)` and assigned indices $0, 1, \dots, N-1$, each with exact `Decimal` route position $P[i]$ and price $C[i]$. Let the destination node have position $D$.

### Why Greedy Fails (And Why DP Is Required)

Consider a route of $550$ miles where:
- Origin station A at mile $0$ costs $\$3.50$/gal
- Station B at mile $200$ costs $\$3.40$/gal (cheaper than A, tempting a naive greedy/near-range rule)
- Station C at mile $400$ costs $\$2.50$/gal (far cheaper)

Even better, suppose a route has an expensive stop near origin and a very cheap stop at mile $450$, OR a cheap stop at mile $100$ (`$2.80`) that can reach mile $550$ (`+450 mi`) directly vs stopping again at mile $300$ (`$2.75`) where remaining miles from $100$ only cost `$2.80` for $200$ miles vs paying `$2.75` for $250$ miles. DP evaluates **every** feasible transition edge $(i \to j)$ with $0 \le P[j] - P[i] \le 500$ globally in backward/forward shortest-path order rather than making myopic local choices.

### Recurrence Relation (Backward DAG Shortest Path)

Let $dp[i] = (\text{cost}, \text{stops}, \text{next\_idx})$ be the minimum total cost (with deterministic tie-breaking on fewer stops, then earlier next-node index) to travel from station $i$ to destination $D$:

- **Base transition directly to destination** (if $D - P[i] \le R$):
  $$\text{direct\_cost}(i) = \frac{D - P[i]}{E} \cdot C[i]$$
  with `stops = 1` (representing the remaining purchase at $i$).

- **Transition to a subsequent station $j > i$** (where $P[j] - P[i] \le R$):
  $$\text{cost}(i \to j) = \frac{P[j] - P[i]}{E} \cdot C[i] + dp[j].\text{cost}$$
  with `stops = 1 + dp[j].stops`.

Because candidate stations are ordered monotonically by $P[0] \le P[1] \le \dots \le P[N-1] \le D$, the graph is a strict Directed Acyclic Graph (DAG). Evaluating $i = N-1, N-2, \dots, 0$ guarantees optimal substructure in a single backward pass:

$$dp[i] = \min\Big(\text{direct}(i),\ \min_{j > i:\ P[j] - P[i] \le R} \big(\text{edge\_cost}(i, j) + dp[j]\big)\Big)$$

### Virtual Origin Selection

Over all eligible origin-area stations $i \in \mathcal{O}$ ($P[i] \le \text{max\_origin\_detour\_miles}$, default $25.0$ miles):
- Station $i$ incurs the first $P[i]$ miles at price $C[i]$ as part of its starting purchase:
  $$\text{total\_cost}(i) = \frac{P[i]}{E} \cdot C[i] + dp[i].\text{cost}$$
- We select $s_1 = \arg\min_{i \in \mathcal{O}} (\text{total\_cost}(i),\ dp[i].\text{stops},\ C[i],\ i)$.

If $\mathcal{O} = \emptyset$ or no $i \in \mathcal{O}$ has a finite $dp[i]$, the algorithm raises `InfeasibleFuelRouteError` (HTTP `422`) rather than inventing a starting fuel price or relaxing the 500-mile cap.

---

## 3. Complexity & Precision Notes

- **Time complexity**: Worst case $O(N^2)$ over corridor candidates along the route, with an early `break` when $P[j] - P[i] > R$ (sliding-window bound). On typical US intercity corridors ($N \approx 60$ to $500$ stations), DP solves in `< 5 ms`.
- **Exact `Decimal` route positions**: All route progress positions $P[i]$ are quantized to `Decimal("0.0001")` miles before edge arithmetic so IEEE-754 float subtraction noise (e.g., `1e-13`) cannot corrupt deterministic fewer-stop tie-breaking between identically priced stations.
