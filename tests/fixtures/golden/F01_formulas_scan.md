# Ladder Bound States: Display and Inline Formulas

## Fixture Author

## 1 Model

We measure a gap of $E \approx - 0 . 2 \mathrm { e V }$ at a bias of $V = 0.050 \mathrm{V}$ and a current of $I = { 1 \mathrm { n A } }$ , with a broadening $\Gamma = 0 . 0 8 0 \mathrm { e V }$ . The molecules $\mathrm { S i _ { 2 } , C _ { 2 } }$ and $\mathrm { O _ { 2 } }$ are treated alike.

The starting Hamiltonian couples two chains with hopping K, diagonal hopping Kr and vertical coupling M:

$$
H = -\sum_n \left[K \left(a_n^\dagger a_{n+1} + a_{n+1}^\dagger a_n \right) + M \left(a_n^\dagger b_n + b_n^\dagger a_n \right) \right] \tag{1}
$$

A general one-particle state is written with a row vector of creation operators:

$$
\left.\chi \right. = \sum_{n = 1}^L \left(a_n^\dagger b_n^\dagger \right) \left(\psi_n^a \right) \left.0 \right. \tag{2}
$$

## 2 Spectrum

With a flux θ per plaquette the two bands are

$$
E_ \pm (q) = -2K \cos q \cos \theta \pm \sqrt{4K^2 \sin^{2}q \sin^2 \theta+\left[M+2Kr \cos q \right]^2} \tag{3}
$$

and the end state decays into the chain as

$$
\psi_n = {\frac{\lambda_1^n-\lambda_2^n}{\lambda_1-\lambda_2}}\psi_1 \tag{4}
$$

## 3 Finite differences

On a uniform grid with spacing h the second derivative is approximated by

$$
{\frac{\partial^2 \psi}{\partial x^2}} = \sum_{n = -N}^{N}C_n \psi(x_i + nh) + O \left(h^{2N+2}\right) \tag{5}
$$

which turns the time-dependent equation

$$
i \hbar { \frac { \partial \Psi } { \partial t } } = - { \frac { \hbar ^ { 2 } } { 2 m } } \nabla ^ { 2 } \Psi + V \Psi\tag{6}
$$

into a sparse eigenvalue problem. The ratio $M/2Kr$ and the angle $\theta = \cos^{-1}(r)$ control the gap; for $r = 1$ and $M = 0$ all states have energy ±2K.
