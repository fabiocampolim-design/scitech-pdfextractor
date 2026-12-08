# Tables With Merged Headers and Numeric Cells

Fixture Author

## 1 Notation

Table 1 lists the symbols used for the communication pattern of a sparse matrix-vector product.

Table 1: Symbols used in the communication model.
<table><tr><td>Symbol</td><td>Definition</td></tr><tr><td>Rows(r)</td><td>Rows of the linear system stored on rank r</td></tr><tr><td>Procs(r)</td><td>Processes to which rank r sends</td></tr><tr><td>Data(r, t)</td><td>Vector indices that rank r sends to rank t</td></tr><tr><td>Nodes(n)</td><td>Ranks located on node n</td></tr><tr><td>Msgs(n, m)</td><td>Messages exchanged between nodes n and m</td></tr></table>

## 2 Timings

Table 2 gives the measured message counts; negative entries mark a reduction relative to the baseline.

Table 2: Message counts for three partitionings.
<table><tr><td>Scheme</td><td>Short</td><td>Long</td><td>Total</td></tr><tr><td>Baseline</td><td>6.3e8</td><td>-1.8e7</td><td>6.1e8</td></tr><tr><td>Node-aware</td><td>2.4e8</td><td>-9.5e6</td><td>2.3e8</td></tr><tr><td>Two-level</td><td>1.1e8</td><td>-4.2e6</td><td>1.1e8</td></tr></table>

## 3 Merged headers

Table 3 has a two-level header: the first row spans two measurement columns, and the first column spans two rows.

Table 3: Two-level header with merged cells.
<table><tr><td rowspan=2 colspan=1>Sample</td><td rowspan=1 colspan=2>Measurement</td><td rowspan=2 colspan=1>Unit</td></tr><tr><td rowspan=1 colspan=1>min</td><td rowspan=1 colspan=1>max</td></tr><tr><td rowspan=1 colspan=1>A</td><td rowspan=1 colspan=1>0.12</td><td rowspan=1 colspan=1>0.48</td><td rowspan=1 colspan=1>eV</td></tr><tr><td rowspan=1 colspan=1>B</td><td rowspan=1 colspan=1>0.05</td><td rowspan=1 colspan=1>0.31</td><td rowspan=1 colspan=1>eV</td></tr></table>
