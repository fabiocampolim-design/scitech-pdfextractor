# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Fixture specification: one Python structure per fixture, from which
build_fixtures.py writes BOTH the LaTeX source (rendered to PDF by TeX Live)
AND the ground-truth JSON. The two can therefore never disagree.

Element kinds (in reading order):
  ("section", title)
  ("para", text)                 text may contain inline math as $...$ and the
                                 TeX accent macros listed in ACCENTS
  ("equation", latex, number)    numbered display equation
  ("table", caption, rows, tex)  rows = expanded grid (list of lists, strings,
                                 rowspan/colspan already filled by repetition);
                                 tex = the tabular body as it appears in the PDF
  ("figure", caption)            a drawn box with a caption (no external image)
  ("itemize", [items])

Fixture-level keys: id, title, author, preamble (extra \\usepackage lines),
twocolumn (bool), header/footer (fancyhdr texts, also recorded as furniture
that must NOT appear in the extraction), font_encoding ("OT1" default, "T1").
"""

ACCENTS = {
    r"\'a": "á", r"\'e": "é", r"\'i": "í", r"\'o": "ó", r"\'u": "ú", r"\'c": "ć",
    r"\`e": "è", r"\`a": "à", r'\"o': "ö", r'\"u': "ü", r'\"a': "ä", r'\"e': "ë",
    r"\~n": "ñ", r"\~a": "ã", r"\^o": "ô", r"\^e": "ê", r"\c{c}": "ç", r"\v{s}": "š", r"\AA{}": "Å",
    r"\o{}": "ø", r"\ss{}": "ß",
}

FIXTURES = [
    {
        "id": "F01_formulas",
        "title": "Ladder Bound States: Display and Inline Formulas",
        "author": "Fixture Author",
        "preamble": [r"\usepackage{amsmath,amssymb}"],
        "elements": [
            ("section", "Model"),
            ("para", r"We measure a gap of $E \approx -0.2\,\mathrm{eV}$ at a bias of "
                     r"$V = 0.050\,\mathrm{V}$ and a current of $I = 1\,\mathrm{nA}$, with a "
                     r"broadening $\Gamma = 0.080\,\mathrm{eV}$. The molecules "
                     r"$\mathrm{Si}_2$, $\mathrm{C}_2$ and $\mathrm{O}_2$ are treated alike."),
            ("para", r"The starting Hamiltonian couples two chains with hopping $K$, "
                     r"diagonal hopping $Kr$ and vertical coupling $M$:"),
            ("equation", r"H = -\sum_{n} \left[ K \left( a_n^\dagger a_{n+1} + a_{n+1}^\dagger a_n \right) "
                         r"+ M \left( a_n^\dagger b_n + b_n^\dagger a_n \right) \right]", 1),
            ("para", r"A general one-particle state is written with a row vector of creation operators:"),
            ("equation", r"|\chi\rangle = \sum_{n=1}^{L} \left( a_n^\dagger \;\; b_n^\dagger \right) "
                         r"\begin{pmatrix} \psi_n^a \\ \psi_n^b \end{pmatrix} |0\rangle", 2),
            ("section", "Spectrum"),
            ("para", r"With a flux $\theta$ per plaquette the two bands are"),
            ("equation", r"E_{\pm}(q) = -2K \cos q \cos\theta \pm \sqrt{4K^2 \sin^2 q \, \sin^2\theta "
                         r"+ \left[ M + 2Kr \cos q \right]^2}", 3),
            ("para", r"and the end state decays into the chain as"),
            ("equation", r"\psi_n = \frac{\lambda_1^n - \lambda_2^n}{\lambda_1 - \lambda_2}\, \psi_1", 4),
            ("section", "Finite differences"),
            ("para", r"On a uniform grid with spacing $h$ the second derivative is approximated by"),
            ("equation", r"\frac{\partial^2 \psi}{\partial x^2} = \sum_{n=-N}^{N} C_n\, \psi(x_i + nh) "
                         r"+ O\!\left(h^{2N+2}\right)", 5),
            ("para", r"which turns the time-dependent equation"),
            ("equation", r"i\hbar \frac{\partial \Psi}{\partial t} = -\frac{\hbar^2}{2m} \nabla^2 \Psi + V\Psi", 6),
            ("para", r"into a sparse eigenvalue problem. The ratio $M/2Kr$ and the angle "
                     r"$\theta = \cos^{-1}(r)$ control the gap; for $r = 1$ and $M = 0$ all states "
                     r"have energy $\pm 2K$."),
        ],
    },
    {
        "id": "F02_tables",
        "title": "Tables With Merged Headers and Numeric Cells",
        "author": "Fixture Author",
        "preamble": [r"\usepackage{amsmath}", r"\usepackage{booktabs}", r"\usepackage{multirow}"],
        "elements": [
            ("section", "Notation"),
            ("para", r"Table~1 lists the symbols used for the communication pattern of a sparse "
                     r"matrix-vector product."),
            ("table", "Symbols used in the communication model.",
             [["Symbol", "Definition"],
              ["Rows(r)", "Rows of the linear system stored on rank r"],
              ["Procs(r)", "Processes to which rank r sends"],
              ["Data(r, t)", "Vector indices that rank r sends to rank t"],
              ["Nodes(n)", "Ranks located on node n"],
              ["Msgs(n, m)", "Messages exchanged between nodes n and m"]],
             "\\begin{tabular}{ll}\n\\toprule\nSymbol & Definition \\\\\n\\midrule\n"
             "Rows(r) & Rows of the linear system stored on rank r \\\\\n"
             "Procs(r) & Processes to which rank r sends \\\\\n"
             "Data(r, t) & Vector indices that rank r sends to rank t \\\\\n"
             "Nodes(n) & Ranks located on node n \\\\\n"
             "Msgs(n, m) & Messages exchanged between nodes n and m \\\\\n"
             "\\bottomrule\n\\end{tabular}"),
            ("section", "Timings"),
            ("para", r"Table~2 gives the measured message counts; negative entries mark a reduction "
                     r"relative to the baseline."),
            ("table", "Message counts for three partitionings.",
             [["Scheme", "Short", "Long", "Total"],
              ["Baseline", "6.3e8", "-1.8e7", "6.1e8"],
              ["Node-aware", "2.4e8", "-9.5e6", "2.3e8"],
              ["Two-level", "1.1e8", "-4.2e6", "1.1e8"]],
             "\\begin{tabular}{lrrr}\n\\hline\nScheme & Short & Long & Total \\\\\n\\hline\n"
             "Baseline & 6.3e8 & -1.8e7 & 6.1e8 \\\\\n"
             "Node-aware & 2.4e8 & -9.5e6 & 2.3e8 \\\\\n"
             "Two-level & 1.1e8 & -4.2e6 & 1.1e8 \\\\\n"
             "\\hline\n\\end{tabular}"),
            ("section", "Merged headers"),
            ("para", r"Table~3 has a two-level header: the first row spans two measurement columns, "
                     r"and the first column spans two rows."),
            ("table", "Two-level header with merged cells.",
             [["Sample", "Measurement", "Measurement", "Unit"],
              ["Sample", "min", "max", "Unit"],
              ["A", "0.12", "0.48", "eV"],
              ["B", "0.05", "0.31", "eV"]],
             "\\begin{tabular}{|l|c|c|l|}\n\\hline\n"
             "\\multirow{2}{*}{Sample} & \\multicolumn{2}{c|}{Measurement} & \\multirow{2}{*}{Unit} \\\\\n"
             "\\cline{2-3}\n & min & max & \\\\\n\\hline\n"
             "A & 0.12 & 0.48 & eV \\\\\n\\hline\n"
             "B & 0.05 & 0.31 & eV \\\\\n\\hline\n\\end{tabular}"),
        ],
    },
    {
        "id": "F03_accents_ot1",
        "title": "Accented Names in the Default OT1 Encoding",
        "author": r"Jos\'e Mart\'inez, Fran\c{c}ois Lef\`evre and Zo\"e M\"uller",
        "preamble": [],
        "font_encoding": "OT1",
        "elements": [
            ("section", "Introduction"),
            ("para", r"The measurements of Mart\'inez and Lef\`evre were repeated by M\"uller at the "
                     r"Instituto de F\'isica Te\'orica and at the Universit\'e de Gen\`eve. Support came "
                     r"from the Ministerio de Ciencia e Innovaci\'on and from the Conselho de "
                     r"Educa\c{c}\~ao. The Schr\"odinger equation was solved on a Gau\ss{}ian grid "
                     r"with a spacing of 0.5~\AA{} near the C\^ote d'Azur station of Dr.\ \v{s}im\'ic."),
            ("section", "Method"),
            ("para", r"Each sample was cooled to 4.2 K and the Gr\"uneisen parameter was extracted "
                     r"from the thermal expansion; the P\'eclet number stayed below 0.01."),
        ],
    },
    {
        "id": "F03b_accents_t1",
        "title": "Accented Names in the T1 Encoding",
        "author": r"Jos\'e Mart\'inez, Fran\c{c}ois Lef\`evre and Zo\"e M\"uller",
        "preamble": [],
        "font_encoding": "T1",
        "elements": [
            ("section", "Introduction"),
            ("para", r"The measurements of Mart\'inez and Lef\`evre were repeated by M\"uller at the "
                     r"Instituto de F\'isica Te\'orica and at the Universit\'e de Gen\`eve. Support came "
                     r"from the Ministerio de Ciencia e Innovaci\'on and from the Conselho de "
                     r"Educa\c{c}\~ao. The Schr\"odinger equation was solved on a Gau\ss{}ian grid "
                     r"with a spacing of 0.5~\AA{} near the C\^ote d'Azur station of Dr.\ \v{s}im\'ic."),
            ("section", "Method"),
            ("para", r"Each sample was cooled to 4.2 K and the Gr\"uneisen parameter was extracted "
                     r"from the thermal expansion; the P\'eclet number stayed below 0.01."),
        ],
    },
    {
        "id": "F04_greek_table",
        "title": "Symmetry Classes: Greek Letters in a Dense Table",
        "author": "Fixture Author",
        "preamble": [r"\usepackage{amsmath,amssymb}"],
        "elements": [
            ("section", "Classification"),
            ("para", r"The ten symmetry classes are labelled by the squares of time reversal $\Theta$, "
                     r"particle-hole $\Xi$ and chiral symmetry $\Pi$; an entry 0 means the symmetry is absent."),
            ("table", "Symmetry classes and their invariants.",
             [["Class", "$\\Theta$", "$\\Xi$", "$\\Pi$", "d = 1", "d = 2", "d = 3"],
              ["A", "0", "0", "0", "0", "$\\mathbb{Z}$", "0"],
              ["AIII", "0", "0", "1", "$\\mathbb{Z}$", "0", "$\\mathbb{Z}$"],
              ["AI", "1", "0", "0", "0", "0", "0"],
              ["BDI", "1", "1", "1", "$\\mathbb{Z}$", "0", "0"],
              ["D", "0", "1", "0", "$\\mathbb{Z}_2$", "$\\mathbb{Z}$", "0"],
              ["DIII", "-1", "1", "1", "$\\mathbb{Z}_2$", "$\\mathbb{Z}_2$", "$\\mathbb{Z}$"],
              ["AII", "-1", "0", "0", "0", "$\\mathbb{Z}_2$", "$\\mathbb{Z}_2$"],
              ["CII", "-1", "-1", "1", "$\\mathbb{Z}$", "0", "$\\mathbb{Z}_2$"],
              ["C", "0", "-1", "0", "0", "$\\mathbb{Z}$", "0"],
              ["CI", "1", "-1", "1", "0", "0", "$\\mathbb{Z}$"]],
             "\\begin{tabular}{lcccccc}\n\\hline\n"
             "Class & $\\Theta$ & $\\Xi$ & $\\Pi$ & d = 1 & d = 2 & d = 3 \\\\\n\\hline\n"
             "A & 0 & 0 & 0 & 0 & $\\mathbb{Z}$ & 0 \\\\\n"
             "AIII & 0 & 0 & 1 & $\\mathbb{Z}$ & 0 & $\\mathbb{Z}$ \\\\\n"
             "AI & 1 & 0 & 0 & 0 & 0 & 0 \\\\\n"
             "BDI & 1 & 1 & 1 & $\\mathbb{Z}$ & 0 & 0 \\\\\n"
             "D & 0 & 1 & 0 & $\\mathbb{Z}_2$ & $\\mathbb{Z}$ & 0 \\\\\n"
             "DIII & -1 & 1 & 1 & $\\mathbb{Z}_2$ & $\\mathbb{Z}_2$ & $\\mathbb{Z}$ \\\\\n"
             "AII & -1 & 0 & 0 & 0 & $\\mathbb{Z}_2$ & $\\mathbb{Z}_2$ \\\\\n"
             "CII & -1 & -1 & 1 & $\\mathbb{Z}$ & 0 & $\\mathbb{Z}_2$ \\\\\n"
             "C & 0 & -1 & 0 & 0 & $\\mathbb{Z}$ & 0 \\\\\n"
             "CI & 1 & -1 & 1 & 0 & 0 & $\\mathbb{Z}$ \\\\\n"
             "\\hline\n\\end{tabular}"),
            ("para", r"Greek letters also appear inline: the gap $\Delta$, the phase $\phi$, the "
                     r"coupling $\lambda$ and the combination $\Xi \Pi = \Theta$."),
        ],
    },
    {
        "id": "F05_furniture_twocol",
        "title": "Two-Column Layout With Running Headers, Footers and a Figure",
        "author": "Fixture Author",
        "preamble": [r"\usepackage{amsmath}", r"\usepackage{fancyhdr}", r"\usepackage{lipsum}"],
        "twocolumn": True,
        "header_left": "Journal of Fixture Physics 12, 345 (2026)",
        "header_right": "FIXTURE ET AL.",
        "footer_center": "Copyright 2026 Fixture Society. Page",
        "elements": [
            ("section", "Introduction"),
            ("para", r"Isolated electronic states appear when a magnetic field is applied to a ladder "
                     r"with diagonal cross links. A single electron inserted into such a system hops "
                     r"around and, with dissipation, settles into a ground state whose wave function "
                     r"is nonvanishing on all sites. When the field is present, phases appear that "
                     r"cause interference; in special cases the states do not diffuse but bind to the "
                     r"ends of the chain."),
            ("para", r"These end states are a manifestation of the surface states discussed long ago. "
                     r"The treatment here is in terms of free fermions hopping on a fixed lattice; "
                     r"no four-fermion interactions are included, and the notation follows the lattice "
                     r"gauge literature so that the later connection to domain-wall fermions is direct."),
            ("figure", "The ladder geometry: two chains with diagonal cross links and a flux per plaquette."),
            ("section", "Half a flux quantum"),
            ("para", r"A particularly interesting limit occurs for half a flux unit per plaquette, "
                     r"$\theta = \pi/2$. The cancellations are most dramatic when $M = 0$ and $r = 1$: "
                     r"all paths from a given site to any location two or more sites away cancel, so "
                     r"electrons cannot diffuse through the system and every state has energy $\pm 2K$."),
            ("equation", r"\psi_1 = \begin{pmatrix} 1 \\ i \end{pmatrix}, \qquad \psi_n = 0 \quad (n \neq 1)", 1),
            ("para", r"The electron cannot hop anywhere because every attempt interferes completely; "
                     r"it is locked onto the end of the chain, and a symmetric state binds to the other "
                     r"end. Rotating the system about the field axis interchanges the two, so they are "
                     r"degenerate, and a sign change of the lower chain maps the Hamiltonian to its "
                     r"negative, so both sit at zero energy."),
            ("section", "Robustness"),
            ("para", r"Moving away from the special point broadens the bands and mixes the solitonic "
                     r"states, but by continuity the end states cannot suddenly disappear: they are "
                     r"robust under small variations of the parameters. In the long-chain limit the "
                     r"symmetries pin them to zero energy; for finite length a mixing exponentially "
                     r"suppressed with the length drives them away from zero."),
            ("itemize", ["hopping K along the chains", "diagonal hopping Kr", "vertical coupling M"]),
            ("para", r"This restriction weakens when the field strength varies: the left-right symmetry "
                     r"keeps the states degenerate but no longer at zero energy, and as the field is "
                     r"reduced they drift until pinched between the bands."),
        ],
    },
]
